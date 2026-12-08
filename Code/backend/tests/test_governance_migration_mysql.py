import secrets
import shutil
import tempfile

import pymysql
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
    def test_old_008_upgrades_to_014_and_reruns(self) -> None:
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
                self.assertEqual([row["version"] for row in first], [f"{i:03d}" for i in range(1, 15)])
                cursor.execute(
                    "SELECT contact, version, auth_epoch FROM platform_accounts WHERE id = %s",
                    (account_id,),
                )
                self.assertEqual(cursor.fetchone(), {"contact": "", "version": 1, "auth_epoch": 2})
                cursor.execute(
                    "SELECT binding.role_version, role.version AS current_version "
                    "FROM platform_account_role_bindings AS binding JOIN platform_roles AS role "
                    "ON role.id = binding.role_id WHERE binding.id = %s",
                    (binding_id,),
                )
                self.assertEqual(cursor.fetchone(), {"role_version": 2, "current_version": 2})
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
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN "
                    "('security_policies','reauth_challenges','password_recovery_requests','export_jobs')",
                )
                self.assertEqual(cursor.fetchone()["total"], 4)
        finally:
            with base_database.connect() as connection, connection.cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS `{database_name}`")
                connection.commit()


    def test_old_010_upgrades_to_014_and_repairs_tenant_admin_action(self) -> None:
        base_database = Database(TEST_URL)
        database_name = "huamei_b4_010_" + secrets.token_hex(6)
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
                    if path.name[:3] <= "010":
                        shutil.copy2(path, old_directory / path.name)
                with patch("app.database.migration._DIRECTORY", old_directory):
                    migrate(temporary)
            account_id = str(uuid4())
            tenant_id = str(uuid4())
            role_id = str(uuid4())
            binding_id = str(uuid4())
            with temporary.transaction() as connection, connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO platform_accounts "
                    "(id, username, display_name, contact, password_hash, status, created_at, version, auth_epoch) "
                    "VALUES (%s, %s, '旧010账号', '', 'unused', 'active', UTC_TIMESTAMP(6), 1, 1)",
                    (account_id, "old010-" + secrets.token_hex(5)),
                )
                cursor.execute(
                    "INSERT INTO tenants (id, code, normalized_code, name, legal_name, subject_identifier, "
                    "normalized_subject_identifier, contact_name, contact_phone, valid_from, valid_until, "
                    "status, version, created_by, created_at, updated_at) VALUES "
                    "(%s, %s, %s, '旧010租户', '旧010主体', %s, %s, '张三', '13800000000', "
                    "'2026-01-01', '2030-12-31', 'active', 1, %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))",
                    (tenant_id, "OLD010-" + secrets.token_hex(4), "OLD010-" + secrets.token_hex(4),
                     "OLD010-SUB-" + secrets.token_hex(4), "OLD010-SUB-" + secrets.token_hex(4), account_id),
                )
                cursor.execute(
                    "INSERT INTO tenant_roles "
                    "(id, tenant_id, code, name, description, version, status, created_at, surface) "
                    "VALUES (%s, %s, 'tenant_admin', '租户管理员', '旧010角色', 1, 'active', "
                    "UTC_TIMESTAMP(6), 'tenant_template')",
                    (role_id, tenant_id),
                )
                cursor.execute(
                    "INSERT INTO tenant_role_actions (tenant_id, role_id, action_id) "
                    "SELECT %s, %s, id FROM permission_actions WHERE code = 'access.role.read'",
                    (tenant_id, role_id),
                )
            migrate(temporary)
            with temporary.transaction() as connection, connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM tenant_role_actions AS role_action "
                    "JOIN permission_actions AS action ON action.id = role_action.action_id "
                    "WHERE role_action.tenant_id = %s AND role_action.role_id = %s "
                    "AND action.code = 'access.effective.check'",
                    (tenant_id, role_id),
                )
                self.assertEqual(cursor.fetchone()["total"], 1)
                cursor.execute("SELECT version FROM tenant_roles WHERE id = %s", (role_id,))
                self.assertEqual(cursor.fetchone()["version"], 3)
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM role_versions AS version_row "
                    "JOIN role_version_actions AS version_action "
                    "ON version_action.role_version_id = version_row.id "
                    "JOIN permission_actions AS action ON action.id = version_action.action_id "
                    "WHERE version_row.role_id = %s AND version_row.version = 3 "
                    "AND action.code IN ('access.effective.check', 'tenant.security.policy.manage')",
                    (role_id,),
                )
                self.assertEqual(cursor.fetchone()["total"], 2)
                cursor.execute("SELECT version FROM schema_migrations ORDER BY version")
                self.assertEqual([row["version"] for row in cursor.fetchall()], [f"{i:03d}" for i in range(1, 15)])
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM information_schema.STATISTICS WHERE "
                    "TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'platform_account_role_bindings' "
                    "AND INDEX_NAME = 'ix_platform_binding_scope_effective'",
                )
                self.assertGreater(cursor.fetchone()["total"], 0)
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM information_schema.TABLE_CONSTRAINTS WHERE "
                    "CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = 'platform_account_role_bindings' "
                    "AND CONSTRAINT_NAME = 'ck_platform_binding_scope_shape'",
                )
                self.assertEqual(cursor.fetchone()["total"], 1)
            with self.assertRaises(pymysql.MySQLError):
                with temporary.transaction() as connection, connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO platform_account_role_bindings "
                        "(id, account_id, role_id, tenant_id, status, valid_from, created_at, "
                        "role_version, scope_type, scope_organization_id) "
                        "SELECT %s, %s, id, NULL, 'active', UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), "
                        "version, 'organization', %s FROM platform_roles WHERE code = 'platform_operator'",
                        (str(uuid4()), account_id, str(uuid4())),
                    )
            migrate(temporary)
        finally:
            with base_database.connect() as connection, connection.cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS `{database_name}`")
                connection.commit()
