import hashlib
import re
from pathlib import Path

from pymysql.cursors import DictCursor

from app.database import Database


_DIRECTORY = Path(__file__).with_name("migrations")
_TABLES = {
    "platform_accounts": (
        ("id:char(36)", "username:varchar(64)", "display_name:varchar(100)",
         "password_hash:varchar(255)", "status:enum('active','disabled')", "created_at:datetime(6)"),
        {"PRIMARY": (False, ("id",)), "username": (False, ("username",))},
    ),
    "platform_sessions": (
        ("id:char(36)", "account_id:char(36)", "token_hash:binary(32)", "user_agent:varchar(255)?",
         "created_at:datetime(6)", "last_seen_at:datetime(6)", "expires_at:datetime(6)",
         "revoked_at:datetime(6)?"),
        {"PRIMARY": (False, ("id",)), "token_hash": (False, ("token_hash",)),
         "ix_platform_sessions_activity": (True, ("account_id", "last_seen_at", "id"))},
    ),
    "platform_login_limits": (
        ("username_hash:binary(32)", "window_started_at:datetime(6)", "failure_count:smallint unsigned"),
        {"PRIMARY": (False, ("username_hash",))},
    ),
    "platform_audit_events": (
        ("id:bigint unsigned", "actor_account_id:char(36)?", "target_session_id:char(36)?",
         "action:varchar(32)", "outcome:varchar(32)", "reason:varchar(200)?", "happened_at:datetime(6)"),
        {"PRIMARY": (False, ("id",)), "ix_platform_audit_actor_time": (True, ("actor_account_id", "happened_at"))},
    ),
}


def migrate(database: Database) -> None:
    versions = sorted(_DIRECTORY.glob("*.sql"))
    if not versions or any(not re.fullmatch(r"\d{3}_[a-z0-9_]+\.sql", path.name) for path in versions):
        raise ValueError("数据库迁移文件名不符合版本规范")
    names = {path.name[:3]: path for path in versions}
    if len(names) != len(versions):
        raise ValueError("存在重复的数据库迁移版本")
    with database.connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT CONCAT('huamei:', LEFT(SHA2(DATABASE(), 256), 54)) AS lock_name")
        lock_name = cursor.fetchone()["lock_name"]
        cursor.execute("SELECT GET_LOCK(%s, 5) AS acquired", (lock_name,))
        if cursor.fetchone()["acquired"] != 1:
            raise ValueError("无法取得数据库迁移锁")
        try:
            _migrate_locked(cursor, names)
            connection.commit()
        finally:
            cursor.execute("SELECT RELEASE_LOCK(%s)", (lock_name,))


def _migrate_locked(cursor: DictCursor, versions: dict[str, Path]) -> None:
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version CHAR(3) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY, "
        "checksum CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, "
        "applied_at DATETIME(6) NOT NULL) ENGINE=InnoDB"
    )
    cursor.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")
    applied = {row["version"]: row["checksum"] for row in cursor.fetchall()}
    if list(applied) != list(versions)[:len(applied)]:
        raise ValueError("数据库迁移历史与当前版本序列不一致")
    for version, path in versions.items():
        # Normalize line endings so Git checkouts on Windows and Linux agree.
        sql = path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        if version in applied:
            if applied[version] != checksum:
                raise ValueError(f"已执行的数据库迁移 {version} 校验失败")
            continue
        if version == "001":
            _validate_original_tables(cursor)
        for statement in sql.split(";"):
            if statement.strip():
                cursor.execute(statement)
        if version == "001":
            _validate_original_tables(cursor, require_all=True)
        cursor.execute(
            "INSERT INTO schema_migrations VALUES (%s, %s, UTC_TIMESTAMP(6))",
            (version, checksum),
        )


def _validate_original_tables(
    cursor: DictCursor, *, require_all: bool = False, allow_additive: bool = False,
) -> None:
    for table, (expected_columns, expected_indexes) in _TABLES.items():
        cursor.execute(
            "SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLLATION_NAME, EXTRA, COLUMN_DEFAULT "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s "
            "ORDER BY ORDINAL_POSITION",
            (table,),
        )
        rows = cursor.fetchall()
        if not rows and not require_all:
            continue
        columns = tuple(
            f'{row["COLUMN_NAME"]}:{row["COLUMN_TYPE"]}' + ("?" if row["IS_NULLABLE"] == "YES" else "")
            for row in rows
        )
        if allow_additive:
            actual_names = {column.split(":", 1)[0] for column in columns}
            expected_names = {column.split(":", 1)[0] for column in expected_columns}
            if not expected_names <= actual_names:
                raise ValueError(f"既有表 {table} 缺少迁移 001 的原始列")
        elif columns != expected_columns:
            raise ValueError(f"既有表 {table} 的列定义与迁移 001 不一致")
        collations = {row["COLUMN_NAME"]: row["COLLATION_NAME"] for row in rows}
        case_sensitive = {
            "platform_accounts": ("id", "username"),
            "platform_sessions": ("id", "account_id"),
            "platform_audit_events": ("actor_account_id", "target_session_id"),
        }
        if any(collations[name] != "ascii_bin" for name in case_sensitive.get(table, ())):
            raise ValueError(f"既有表 {table} 的标识字段排序规则与迁移 001 不一致")
        if table == "platform_audit_events" and rows[0]["EXTRA"] != "auto_increment":
            raise ValueError("既有平台审计表缺少自增主键")
        if table == "platform_accounts" and next(row for row in rows if row["COLUMN_NAME"] == "status")["COLUMN_DEFAULT"] != "active":
            raise ValueError("既有平台账号状态默认值与迁移 001 不一致")
        cursor.execute(
            "SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY INDEX_NAME, SEQ_IN_INDEX",
            (table,),
        )
        indexes = {}
        for row in cursor.fetchall():
            name = row["INDEX_NAME"]
            non_unique, members = indexes.setdefault(name, (bool(row["NON_UNIQUE"]), []))
            members.append(row["COLUMN_NAME"])
        actual = {name: (non_unique, tuple(members)) for name, (non_unique, members) in indexes.items()}
        if actual != expected_indexes:
            raise ValueError(f"既有表 {table} 的索引与迁移 001 不一致")
        cursor.execute(
            "SELECT COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME "
            "FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND REFERENCED_TABLE_SCHEMA=DATABASE()",
            (table,),
        )
        keys = {(row["COLUMN_NAME"], row["REFERENCED_TABLE_NAME"], row["REFERENCED_COLUMN_NAME"])
                for row in cursor.fetchall()}
        expected_keys = {("account_id", "platform_accounts", "id")} if table == "platform_sessions" else set()
        if keys != expected_keys:
            raise ValueError(f"既有表 {table} 的外键与迁移 001 不一致")
