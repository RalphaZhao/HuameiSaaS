import secrets
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from app.database import Database
from app.database.migration import migrate
from tests.governance_support import TEST_URL


MIGRATIONS = Path(__file__).resolve().parents[1] / "app" / "database" / "migrations"


@skipUnless(TEST_URL, "设置 HUAMEI_TEST_MYSQL_URL 以在专用 MySQL 测试库执行")
class GovernanceMigrationMySQLTests(TestCase):
    def test_old_008_upgrades_to_010_and_reruns(self) -> None:
        base_database = Database(TEST_URL)
        database_name = "huamei_b4_upgrade_" + secrets.token_hex(6)
        parsed = urlsplit(TEST_URL)
        temporary_url = urlunsplit((parsed.scheme, parsed.netloc, "/" + database_name, "", ""))
        with base_database.connect() as connection, connection.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE `{database_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
            connection.commit()
        temporary = Database(temporary_url)
        try:
            with tempfile.TemporaryDirectory() as directory:
                old_directory = Path(directory)
                for path in sorted(MIGRATIONS.glob("*.sql")):
                    if path.name[:3] <= "008":
                        shutil.copy2(path, old_directory / path.name)
                with patch("app.database.migration._DIRECTORY", old_directory):
                    migrate(temporary)
                with temporary.transaction() as connection, connection.cursor() as cursor:
                    cursor.execute("SELECT version FROM schema_migrations ORDER BY version")
                    self.assertEqual([row["version"] for row in cursor.fetchall()], [f"{i:03d}" for i in range(1, 9)])
                    account_id = str(uuid4())
                    binding_id = str(uuid4())
                    cursor.execute(
                        "INSERT INTO platform_accounts (id, username, display_name, password_hash, status, created_at) "
                        "VALUES (%s, %s, '旧账号', 'unused', 'active', UTC_TIMESTAMP(6))",
                        (account_id, "old-" + secrets.token_hex(5)),
                    )
                    cursor.execute(
                        "INSERT INTO platform_account_role_bindings "
                        "(id, account_id, role_id, status, valid_from, created_at) "
                        "SELECT %s, %s, id, 'active', UTC_TIMESTAMP(6), UTC_TIMESTAMP(6) "
                        "FROM platform_roles WHERE code = 'platform_admin'",
                        (binding_id, account_id),
                    )
            migrate(temporary)
            with temporary.transaction() as connection, connection.cursor() as cursor:
                cursor.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")
                first = list(cursor.fetchall())
                self.assertEqual([row["version"] for row in first], [f"{i:03d}" for i in range(1, 11)])
                cursor.execute(
                    "SELECT contact, version, auth_epoch FROM platform_accounts WHERE id = %s",
                    (account_id,),
                )
                self.assertEqual(cursor.fetchone(), {"contact": "", "version": 1, "auth_epoch": 1})
                cursor.execute(
                    "SELECT binding.role_version, role.version AS current_version "
                    "FROM platform_account_role_bindings AS binding JOIN platform_roles AS role "
                    "ON role.id = binding.role_id WHERE binding.id = %s",
                    (binding_id,),
                )
                self.assertEqual(cursor.fetchone(), {"role_version": 1, "current_version": 1})
                cursor.execute("SELECT COUNT(*) AS total FROM role_versions")
                self.assertGreaterEqual(cursor.fetchone()["total"], 4)
            migrate(temporary)
            with temporary.transaction() as connection, connection.cursor() as cursor:
                cursor.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")
                self.assertEqual(list(cursor.fetchall()), first)
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN "
                    "('role_versions', 'role_version_actions', 'access_role_revision_previews')",
                )
                self.assertEqual(cursor.fetchone()["total"], 3)
        finally:
            with base_database.connect() as connection, connection.cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS `{database_name}`")
                connection.commit()