import argparse
import sys
from datetime import UTC, datetime
from getpass import getpass
from pathlib import Path
from uuid import uuid4

import pymysql
from pydantic import TypeAdapter, ValidationError

from app.config import Settings
from app.database import Database
from app.database.auth import AuthRepository
from app.models.auth import Username
from app.services.auth import PASSWORDS


def migrate(database: Database) -> None:
    migrations = Path(__file__).parent / "database" / "migrations"
    with database.connect() as connection, connection.cursor() as cursor:
        for migration in sorted(migrations.glob("*.sql")):
            for statement in migration.read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    cursor.execute(statement)


def create_platform_account(database: Database, username: str, display_name: str, password: str) -> None:
    try:
        username = TypeAdapter(Username).validate_python(username).lower()
    except ValidationError:
        raise ValueError("账号名称格式无效") from None
    display_name = display_name.strip()
    if not 1 <= len(display_name) <= 100:
        raise ValueError("显示名称长度必须为 1 至 100 个字符")
    if not 12 <= len(password) <= 128:
        raise ValueError("密码长度必须为 12 至 128 个字符")
    with database.transaction() as connection:
        try:
            AuthRepository(connection).create_account(
                str(uuid4()), username, display_name, PASSWORDS.hash(password),
                datetime.now(UTC).replace(tzinfo=None),
            )
        except pymysql.err.IntegrityError as error:
            if error.args[0] == 1062:
                raise ValueError("该账号已存在") from None
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="华美 SaaS 数据库管理")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="创建当前业务版本的数据库表")
    account = commands.add_parser("create-platform-account", help="创建一个平台账号")
    account.add_argument("--username", required=True)
    account.add_argument("--display-name", required=True)
    account.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args()
    try:
        settings = Settings()
        if settings.mysql_url is None:
            raise ValueError("请先设置 HUAMEI_MYSQL_URL")
        database = Database(settings.mysql_url.get_secret_value())
        if args.command == "migrate":
            migrate(database)
            print("数据库迁移完成")
        else:
            if args.password_stdin:
                password = sys.stdin.readline().rstrip("\r\n")
            else:
                password = getpass("密码：")
                if password != getpass("确认密码："):
                    raise ValueError("两次密码输入不同")
            create_platform_account(database, args.username, args.display_name, password)
            print("平台账号已创建")
    except ValidationError:
        print("环境配置无效", file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except pymysql.MySQLError:
        print("数据库操作失败，请检查连接、权限和表结构", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
