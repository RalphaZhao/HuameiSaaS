import argparse
import json
import sys
from datetime import UTC, datetime
from getpass import getpass
from uuid import uuid4

import pymysql
from pydantic import TypeAdapter, ValidationError

from app.config import Settings
from app.database import Database
from app.database.auth import AuthRepository
from app.database.migration import migrate
from app.models.auth import Username
from app.services.access import AccessError
from app.services.auth import PASSWORDS
from app.services.production import validate_production
from app.services.recovery_outbox import RecoveryOutboxService
from app.services.tenant_control import TenantControlService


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


def assign_platform_role(
    database: Database, username: str, role_code: str, tenant_code: str | None = None,
) -> dict:
    return TenantControlService(database).assign_platform_role(username, role_code, tenant_code)


def issue_tenant_invitation(
    database: Database, invitation_id: str, delivery_note: str | None = None,
) -> tuple[dict, str]:
    return TenantControlService(database).issue_invitation(invitation_id, delivery_note)


def retry_invitation_outbox(
    database: Database, settings: Settings, invitation_id: str,
) -> bool:
    return TenantControlService(database).retry_invitation_delivery(
        settings, invitation_id, str(uuid4()),
    )


def export_tenant_invitation_token(
    database: Database, settings: Settings, invitation_id: str,
) -> str:
    return TenantControlService(database).export_invitation_token(settings, invitation_id)


def retry_recovery_outbox(
    database: Database, settings: Settings, recovery_request_id: str,
) -> bool:
    return RecoveryOutboxService(database, settings).attempt(
        recovery_request_id, str(uuid4()),
    )


def assign_tenant_admin_scope(database: Database, tenant_code: str, username: str) -> dict:
    return TenantControlService(database).assign_tenant_admin_scope(tenant_code, username)


def main() -> int:
    parser = argparse.ArgumentParser(description="华美 SaaS 数据库管理")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="创建当前业务版本的数据库表")
    production_check = commands.add_parser("production-check", help="校验生产环境安全门禁")
    production_check.add_argument("--strict", action="store_true")
    account = commands.add_parser("create-platform-account", help="创建一个平台账号")
    account.add_argument("--username", required=True)
    account.add_argument("--display-name", required=True)
    account.add_argument("--password-stdin", action="store_true")
    assignment = commands.add_parser("assign-platform-role", help="为平台账号分配全局或租户范围角色")
    assignment.add_argument("--username", required=True)
    assignment.add_argument("--role", required=True)
    assignment.add_argument("--tenant-code")
    tenant_scope = commands.add_parser("assign-tenant-admin-scope", help="为存量租户管理员补授租户级范围")
    tenant_scope.add_argument("--tenant-code", required=True)
    tenant_scope.add_argument("--username", required=True)
    invitation = commands.add_parser("issue-tenant-invitation", help="受控签发租户成员邀请")
    invitation.add_argument("--invitation-id", required=True)
    invitation.add_argument("--note")
    retry = commands.add_parser("retry-invitation-outbox", help="重试租户邀请受控投递")
    retry.add_argument("--invitation-id", required=True)
    export_token = commands.add_parser("export-invitation-token", help="受控导出加密 outbox 邀请令牌")
    export_token.add_argument("--invitation-id", required=True)
    recovery_retry = commands.add_parser("retry-recovery-outbox", help="重试密码找回受控投递")
    recovery_retry.add_argument("--request-id", required=True)
    args = parser.parse_args()
    try:
        settings = Settings()
        if args.command == "production-check":
            validate_production(settings, strict=args.strict)
            print("生产安全门禁通过")
            return 0
        if settings.mysql_url is None:
            raise ValueError("请先设置 HUAMEI_MYSQL_URL")
        database = Database(settings.mysql_url.get_secret_value())
        if args.command == "migrate":
            migrate(database)
            print("数据库迁移完成")
        elif args.command == "create-platform-account":
            if args.password_stdin:
                password = sys.stdin.readline().rstrip("\r\n")
            else:
                password = getpass("密码：")
                if password != getpass("确认密码："):
                    raise ValueError("两次密码输入不同")
            create_platform_account(database, args.username, args.display_name, password)
            print("平台账号已创建")
        elif args.command == "assign-platform-role":
            result = assign_platform_role(database, args.username, args.role, args.tenant_code)
            print(json.dumps(result, ensure_ascii=False))
        elif args.command == "assign-tenant-admin-scope":
            result = assign_tenant_admin_scope(database, args.tenant_code, args.username)
            print(json.dumps(result, ensure_ascii=False))
        elif args.command == "retry-invitation-outbox":
            delivered = retry_invitation_outbox(database, settings, args.invitation_id)
            print("邀请投递完成" if delivered else "邀请仍待重试")
        elif args.command == "export-invitation-token":
            print(export_tenant_invitation_token(database, settings, args.invitation_id))
        elif args.command == "retry-recovery-outbox":
            delivered = retry_recovery_outbox(database, settings, args.request_id)
            print("找回投递完成" if delivered else "找回仍待重试")
        else:
            metadata, token = issue_tenant_invitation(database, args.invitation_id, args.note)
            print(json.dumps(metadata, ensure_ascii=False))
            print("一次性激活令牌（仅显示本次）：" + token)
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
