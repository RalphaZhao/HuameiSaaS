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

    def binding_rows(
        self, account_id: str, now: datetime, tenant_id: str | None = None, *,
        all_bindings: bool = False,
    ) -> list[dict]:
        parameters = {"account_id": account_id, "now": now, "tenant_id": tenant_id}
        read_all_clause = (
            "EXISTS (SELECT 1 FROM platform_role_actions AS read_all_action "
            "JOIN permission_actions AS read_all_permission "
            "ON read_all_permission.id = read_all_action.action_id "
            "WHERE read_all_action.role_id = role.id "
            "AND read_all_permission.code = 'platform.tenant.read_all')"
        )
        if all_bindings:
            tenant_clause = f"(binding.tenant_id IS NOT NULL OR {read_all_clause})"
        elif tenant_id is None:
            tenant_clause = "binding.tenant_id IS NULL"
        else:
            tenant_clause = f"(binding.tenant_id = %(tenant_id)s OR {read_all_clause})"
        return self._all(
            "SELECT binding.id, binding.tenant_id, binding.scope_type, "
            "binding.scope_organization_id, binding.scope_store_id, binding.scope_department_id, "
            "role.code AS role_code, permission.code AS action_code "
            "FROM platform_account_role_bindings AS binding "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE binding.account_id = %(account_id)s AND " + _BINDING_ACTIVE + " "
            "AND " + tenant_clause,
            parameters,
        )

    def tenant_actions(self, account_id: str, tenant_id: str, now: datetime) -> set[str]:
        return {
            row["action_code"] for row in self.binding_rows(account_id, now, tenant_id)
            if _scope_action_compatible(row["action_code"], row["scope_type"])
        }

    def all_tenant_actions(self, account_id: str, now: datetime) -> set[str]:
        return {
            row["action_code"] for row in self.binding_rows(account_id, now, all_bindings=True)
            if _scope_action_compatible(row["action_code"], row["scope_type"])
        }

    def tenant_scopes(self, account_id: str, tenant_id: str, now: datetime) -> list[dict]:
        return self._all(
            "SELECT DISTINCT binding.tenant_id, binding.scope_type, "
            "binding.scope_organization_id, binding.scope_store_id, binding.scope_department_id "
            "FROM platform_account_role_bindings AS binding "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "WHERE binding.account_id = %(account_id)s AND " + _BINDING_ACTIVE + " "
            "AND (binding.tenant_id = %(tenant_id)s OR EXISTS ("
            "SELECT 1 FROM platform_role_actions AS read_all_action "
            "JOIN permission_actions AS read_all_permission "
            "ON read_all_permission.id = read_all_action.action_id "
            "WHERE read_all_action.role_id = role.id "
            "AND read_all_permission.code = 'platform.tenant.read_all')) "
            "ORDER BY binding.scope_organization_id, binding.scope_store_id, binding.scope_department_id",
            {"account_id": account_id, "now": now, "tenant_id": tenant_id},
        )

    def authorized_tenant_ids(self, account_id: str, now: datetime) -> tuple[bool, set[str]]:
        rows = self.binding_rows(account_id, now, all_bindings=True)
        global_scope = any(row["tenant_id"] is None and row["scope_type"] == "tenant" for row in rows)
        return global_scope, {row["tenant_id"] for row in rows if row["tenant_id"] is not None}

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

    def _all(self, sql: str, parameters: tuple) -> list[dict]:
        with self._connection.cursor(DictCursor) as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)


TENANT_GLOBAL_ACTIONS = {
    "tenant.organization.create",
    "tenant.role.manage",
    "access.role.manage",
}


def _scope_action_compatible(action: str, scope_type: str) -> bool:
    if action in TENANT_GLOBAL_ACTIONS:
        return scope_type == "tenant"
    if action == "tenant.organization.manage":
        return scope_type in {"tenant", "organization"}
    if action == "tenant.store.manage":
        return scope_type in {"tenant", "organization", "store"}
    if action == "tenant.department.manage":
        return scope_type in {"tenant", "organization", "store", "department"}
    return True
