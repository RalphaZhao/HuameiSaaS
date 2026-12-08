from datetime import datetime

from pymysql.connections import Connection
from pymysql.cursors import DictCursor


_BINDING_ACTIVE = (
    "binding.status = 'active' AND role.status = 'active' "
    "AND binding.valid_from <= %(now)s "
    "AND (binding.valid_until IS NULL OR binding.valid_until > %(now)s)"
)


class PermissionRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def has_global_action(self, account_id: str, action: str, now: datetime) -> bool:
        row = self._one(
            "SELECT 1 AS granted "
            "FROM platform_account_role_bindings AS binding "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE binding.account_id = %(account_id)s AND binding.tenant_id IS NULL "
            "AND permission.code = %(action)s AND " + _BINDING_ACTIVE + " LIMIT 1",
            {"account_id": account_id, "action": action, "now": now},
        )
        return row is not None

    def global_actions(self, account_id: str, now: datetime) -> set[str]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT permission.code "
                "FROM platform_account_role_bindings AS binding "
                "JOIN platform_roles AS role ON role.id = binding.role_id "
                "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
                "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
                "WHERE binding.account_id = %(account_id)s AND binding.tenant_id IS NULL "
                "AND " + _BINDING_ACTIVE,
                {"account_id": account_id, "now": now},
            )
            return {row["code"] for row in cursor.fetchall()}

    def tenant_actions(self, account_id: str, tenant_id: str, now: datetime) -> set[str]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT permission.code "
                "FROM platform_account_role_bindings AS binding "
                "JOIN platform_roles AS role ON role.id = binding.role_id "
                "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
                "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
                "WHERE binding.account_id = %(account_id)s AND " + _BINDING_ACTIVE + " "
                "AND (binding.tenant_id = %(tenant_id)s "
                "OR (binding.tenant_id IS NULL AND EXISTS ("
                "SELECT 1 FROM platform_role_actions AS admin_action "
                "JOIN permission_actions AS admin_permission ON admin_permission.id = admin_action.action_id "
                "WHERE admin_action.role_id = role.id AND admin_permission.code = 'platform.tenant.read_all'"
                ")))",
                {"account_id": account_id, "tenant_id": tenant_id, "now": now},
            )
            return {row["code"] for row in cursor.fetchall()}

    def lock_platform_account(self, username: str) -> dict | None:
        return self._one(
            "SELECT id, username, display_name, status FROM platform_accounts "
            "WHERE username = %s FOR UPDATE",
            (username,),
        )

    def assign_role(
        self, binding_id: str, account_id: str, role_code: str, tenant_id: str | None,
        now: datetime, created_by: str | None = None,
    ) -> dict:
        role = self._one(
            "SELECT id, code, status FROM platform_roles WHERE code = %s", (role_code,),
        )
        if role is None or role["status"] != "active":
            raise ValueError("平台角色不存在或已停用")
        existing = self._one(
            "SELECT id, status FROM platform_account_role_bindings "
            "WHERE account_id = %s AND role_id = %s AND tenant_key = %s FOR UPDATE",
            (account_id, role["id"], tenant_id or ""),
        )
        if existing:
            self._write(
                "UPDATE platform_account_role_bindings "
                "SET status = 'active', valid_from = %s, valid_until = NULL, created_by = %s, created_at = %s "
                "WHERE id = %s",
                (now, created_by, now, existing["id"]),
            )
            return {**role, "binding_id": existing["id"]}
        self._write(
            "INSERT INTO platform_account_role_bindings "
            "(id, account_id, role_id, tenant_id, status, valid_from, valid_until, created_by, created_at) "
            "VALUES (%s, %s, %s, %s, 'active', %s, NULL, %s, %s)",
            (binding_id, account_id, role["id"], tenant_id, now, created_by, now),
        )
        return {**role, "binding_id": binding_id}

    def _one(self, sql: str, parameters: dict | tuple) -> dict | None:
        with self._connection.cursor(DictCursor) as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)