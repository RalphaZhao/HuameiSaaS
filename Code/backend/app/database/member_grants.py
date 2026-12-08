from datetime import datetime

from pymysql.connections import Connection


class MemberGrantRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock_tenant(self, tenant_id: str) -> dict | None:
        return self._one(
            "SELECT id, status, version, valid_from, valid_until FROM tenants WHERE id = %s FOR UPDATE",
            (tenant_id,),
        )

    def find_member(self, tenant_id: str, member_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, username, display_name, status, version, auth_epoch, grant_revision "
            "FROM tenant_members WHERE tenant_id = %s AND id = %s"
            + (" FOR UPDATE" if for_update else ""),
            (tenant_id, member_id),
        )

    def find_role(self, tenant_id: str, role_id: str) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, code, name, version, status, surface "
            "FROM tenant_roles WHERE tenant_id = %s AND id = %s",
            (tenant_id, role_id),
        )

    def role_actions(self, tenant_id: str, role_id: str) -> set[str]:
        return {
            row["code"] for row in self._all(
                "SELECT action.code FROM tenant_role_actions AS role_action "
                "JOIN permission_actions AS action ON action.id = role_action.action_id "
                "WHERE role_action.tenant_id = %s AND role_action.role_id = %s",
                (tenant_id, role_id),
            )
        }

    def grants(self, tenant_id: str, member_id: str) -> list[dict]:
        return self._all(
            "SELECT grant_row.id, grant_row.member_id, grant_row.role_id, grant_row.scope_type, "
            "grant_row.scope_organization_id, grant_row.scope_store_id, grant_row.scope_department_id, "
            "grant_row.status, grant_row.valid_from, grant_row.valid_until, grant_row.basis, "
            "grant_row.revoked_reason, grant_row.role_version, grant_row.created_at, "
            "role.code AS role_code, role.name AS role_name, role.version AS current_role_version, "
            "role.status AS role_status FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id "
            "AND role.id = grant_row.role_id WHERE grant_row.tenant_id = %s "
            "AND grant_row.member_id = %s ORDER BY grant_row.created_at, grant_row.id",
            (tenant_id, member_id),
        )

    def effective_grants(self, tenant_id: str, member_id: str, at: datetime) -> list[dict]:
        return self._all(
            "SELECT grant_row.id, grant_row.role_id, grant_row.scope_type, "
            "grant_row.scope_organization_id, grant_row.scope_store_id, grant_row.scope_department_id, "
            "grant_row.role_version, role.name AS role_name, role.version AS current_role_version "
            "FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "LEFT JOIN tenant_organizations AS organization ON organization.tenant_id = grant_row.tenant_id "
            "AND organization.id = grant_row.scope_organization_id "
            "LEFT JOIN tenant_stores AS store_row ON store_row.tenant_id = grant_row.tenant_id "
            "AND store_row.organization_id = grant_row.scope_organization_id "
            "AND store_row.id = grant_row.scope_store_id "
            "LEFT JOIN tenant_departments AS department ON department.tenant_id = grant_row.tenant_id "
            "AND department.organization_id = grant_row.scope_organization_id "
            "AND department.id = grant_row.scope_department_id "
            "WHERE grant_row.tenant_id = %s AND grant_row.member_id = %s "
            "AND grant_row.status = 'active' AND grant_row.valid_from <= %s "
            "AND grant_row.valid_until > %s AND role.status = 'active' "
            "AND (grant_row.scope_type = 'tenant' OR (organization.status = 'active' "
            "AND (store_row.id IS NULL OR store_row.status = 'active') "
            "AND (department.id IS NULL OR department.status = 'active')))",
            (tenant_id, member_id, at, at),
        )

    def scope_chain_valid(
        self, tenant_id: str, organization_id: str | None, store_id: str | None,
        department_id: str | None,
    ) -> bool:
        if organization_id is None:
            return store_id is None and department_id is None
        row = self._one(
            "SELECT organization.id AS organization_id, store_row.id AS store_id, "
            "department.id AS department_id, department.store_id AS department_store_id "
            "FROM tenant_organizations AS organization "
            "LEFT JOIN tenant_stores AS store_row ON store_row.tenant_id = organization.tenant_id "
            "AND store_row.organization_id = organization.id AND store_row.id = %s "
            "LEFT JOIN tenant_departments AS department ON department.tenant_id = organization.tenant_id "
            "AND department.organization_id = organization.id AND department.id = %s "
            "WHERE organization.tenant_id = %s AND organization.id = %s",
            (store_id, department_id, tenant_id, organization_id),
        )
        if row is None:
            return False
        if store_id is not None and row["store_id"] is None:
            return False
        if department_id is None:
            return True
        return row["department_id"] is not None and row["department_store_id"] == store_id

    def insert_grant(
        self, grant_id: str, tenant_id: str, member_id: str, role_id: str,
        role_version: int, scope_type: str, organization_id: str | None, store_id: str | None,
        department_id: str | None, starts_at: datetime, ends_at: datetime, basis: str,
        granted_by: str | None, granted_by_member_id: str | None, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_member_grants "
            "(id, tenant_id, member_id, role_id, scope_type, scope_organization_id, scope_store_id, "
            "scope_department_id, status, valid_from, valid_until, granted_by, created_at, "
            "role_version, basis, granted_by_member_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s)",
            (grant_id, tenant_id, member_id, role_id, scope_type, organization_id, store_id,
             department_id, starts_at, ends_at, granted_by, now, role_version, basis,
             granted_by_member_id),
        )

    def revoke_grant(
        self, tenant_id: str, member_id: str, grant_id: str, reason: str, now: datetime,
    ) -> bool:
        return self._write_count(
            "UPDATE tenant_member_grants SET status = 'revoked', revoked_reason = %s, "
            "revoked_at = %s WHERE tenant_id = %s AND member_id = %s AND id = %s "
            "AND status <> 'revoked'",
            (reason, now, tenant_id, member_id, grant_id),
        ) > 0

    def revoke_all(self, tenant_id: str, member_id: str, reason: str, now: datetime) -> int:
        return self._write_count(
            "UPDATE tenant_member_grants SET status = 'revoked', revoked_reason = %s, "
            "revoked_at = %s WHERE tenant_id = %s AND member_id = %s AND status <> 'revoked'",
            (reason, now, tenant_id, member_id),
        )

    def bump_revision(self, tenant_id: str, member_id: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_members SET grant_revision = grant_revision + 1, "
            "auth_epoch = auth_epoch + 1, updated_at = %s WHERE tenant_id = %s AND id = %s",
            (now, tenant_id, member_id),
        )

    def count_other_tenant_admins(
        self, tenant_id: str, excluded_member_id: str, at: datetime,
    ) -> int:
        row = self._one(
            "SELECT COUNT(DISTINCT member.id) AS total FROM tenant_members AS member "
            "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
            "AND grant_row.member_id = member.id AND grant_row.status = 'active' "
            "AND grant_row.scope_type = 'tenant' AND grant_row.valid_from <= %s "
            "AND grant_row.valid_until > %s JOIN tenant_roles AS role "
            "ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "WHERE member.tenant_id = %s AND member.id <> %s AND member.status = 'active' "
            "AND role.status = 'active' AND role.code = 'tenant_admin'",
            (at, at, tenant_id, excluded_member_id),
        )
        return int(row["total"])

    def tenant_status(self, tenant_id: str) -> str | None:
        row = self._one("SELECT status FROM tenants WHERE id = %s", (tenant_id,))
        return row["status"] if row else None

    def platform_account(self, account_id: str) -> dict | None:
        return self._one(
            "SELECT id, username, display_name, status, auth_epoch FROM platform_accounts WHERE id = %s",
            (account_id,),
        )

    def platform_effective_roles(
        self, account_id: str, tenant_id: str, at: datetime,
    ) -> list[dict]:
        return self._all(
            "SELECT binding.role_id, role.name AS role_name, binding.role_version, "
            "role.version AS current_role_version, action.code AS action_code, "
            "binding.tenant_id, binding.scope_type, binding.scope_organization_id, "
            "binding.scope_store_id, binding.scope_department_id "
            "FROM platform_account_role_bindings AS binding "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
            "JOIN permission_actions AS action ON action.id = role_action.action_id "
            "WHERE binding.account_id = %s AND binding.status = 'active' "
            "AND binding.valid_from <= %s AND (binding.valid_until IS NULL OR binding.valid_until > %s) "
            "AND role.status = 'active' AND (binding.tenant_id IS NULL OR binding.tenant_id = %s)",
            (account_id, at, at, tenant_id),
        )

    def _one(self, sql: str, parameters: tuple) -> dict | None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def _all(self, sql: str, parameters: tuple) -> list[dict]:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)

    def _write_count(self, sql: str, parameters: tuple) -> int:
        with self._connection.cursor() as cursor:
            return cursor.execute(sql, parameters)