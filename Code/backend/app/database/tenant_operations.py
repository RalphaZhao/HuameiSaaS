import json
from datetime import date, datetime
from typing import Any

from pymysql.connections import Connection


class TenantOperationsRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def list_organizations(self, tenant_id: str, query: str, status: str | None) -> list[dict]:
        conditions = ["tenant_id = %s"]
        parameters: list[Any] = [tenant_id]
        if query:
            conditions.append("(name LIKE %s OR normalized_code LIKE %s)")
            parameters.extend((f"%{query}%", f"%{query.upper()}%"))
        if status:
            conditions.append("status = %s")
            parameters.append(status)
        return self._all(
            "SELECT id, tenant_id, code, name, status, version FROM tenant_organizations "
            f"WHERE {' AND '.join(conditions)} ORDER BY created_at, id",
            tuple(parameters),
        )

    def list_stores(self, tenant_id: str, query: str, status: str | None) -> list[dict]:
        conditions = ["store_row.tenant_id = %s"]
        parameters: list[Any] = [tenant_id]
        if query:
            conditions.append("(store_row.name LIKE %s OR store_row.normalized_code LIKE %s)")
            parameters.extend((f"%{query}%", f"%{query.upper()}%"))
        if status:
            conditions.append("store_row.status = %s")
            parameters.append(status)
        return self._all(
            "SELECT store_row.id, store_row.tenant_id, store_row.organization_id, store_row.code, "
            "store_row.name, store_row.address, store_row.confirmed_by, store_row.status, "
            "store_row.version FROM tenant_stores AS store_row "
            f"WHERE {' AND '.join(conditions)} ORDER BY store_row.created_at, store_row.id",
            tuple(parameters),
        )

    def list_departments(self, tenant_id: str, query: str, status: str | None) -> list[dict]:
        conditions = ["department.tenant_id = %s"]
        parameters: list[Any] = [tenant_id]
        if query:
            conditions.append("(department.name LIKE %s OR department.normalized_code LIKE %s)")
            parameters.extend((f"%{query}%", f"%{query.upper()}%"))
        if status:
            conditions.append("department.status = %s")
            parameters.append(status)
        return self._all(
            "SELECT department.id, department.tenant_id, department.organization_id, "
            "department.store_id, department.code, department.name, department.scope, "
            "department.status, department.version FROM tenant_departments AS department "
            f"WHERE {' AND '.join(conditions)} ORDER BY department.created_at, department.id",
            tuple(parameters),
        )

    def find_organization(self, tenant_id: str, organization_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, code, name, status, version FROM tenant_organizations "
            "WHERE tenant_id = %s AND id = %s" + (" FOR UPDATE" if for_update else ""),
            (tenant_id, organization_id),
        )

    def find_store(self, tenant_id: str, store_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, organization_id, code, name, address, confirmed_by, status, version "
            "FROM tenant_stores WHERE tenant_id = %s AND id = %s" + (" FOR UPDATE" if for_update else ""),
            (tenant_id, store_id),
        )

    def find_department(self, tenant_id: str, department_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, organization_id, store_id, code, name, scope, status, version "
            "FROM tenant_departments WHERE tenant_id = %s AND id = %s" + (" FOR UPDATE" if for_update else ""),
            (tenant_id, department_id),
        )

    def create_organization(
        self, organization_id: str, tenant_id: str, code: str, normalized_code: str,
        name: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_organizations "
            "(id, tenant_id, code, normalized_code, name, status, version, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, 'active', 1, %s, %s)",
            (organization_id, tenant_id, code, normalized_code, name, now, now),
        )

    def update_organization(
        self, tenant_id: str, organization_id: str, code: str, normalized_code: str,
        name: str, now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenant_organizations SET code = %s, normalized_code = %s, name = %s, "
            "version = version + 1, updated_at = %s WHERE tenant_id = %s AND id = %s",
            (code, normalized_code, name, now, tenant_id, organization_id),
        )

    def set_organization_status(self, tenant_id: str, organization_id: str, status: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_organizations SET status = %s, version = version + 1, updated_at = %s "
            "WHERE tenant_id = %s AND id = %s",
            (status, now, tenant_id, organization_id),
        )

    def create_store(
        self, store_id: str, tenant_id: str, organization_id: str, code: str,
        normalized_code: str, name: str, address: str, confirmed_by: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_stores "
            "(id, tenant_id, organization_id, code, normalized_code, name, address, confirmed_by, "
            "status, version, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', 1, %s, %s)",
            (store_id, tenant_id, organization_id, code, normalized_code, name, address,
             confirmed_by, now, now),
        )

    def update_store(
        self, tenant_id: str, store_id: str, organization_id: str, code: str,
        normalized_code: str, name: str, address: str, confirmed_by: str, now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenant_stores SET organization_id = %s, code = %s, normalized_code = %s, "
            "name = %s, address = %s, confirmed_by = %s, version = version + 1, updated_at = %s "
            "WHERE tenant_id = %s AND id = %s",
            (organization_id, code, normalized_code, name, address, confirmed_by, now, tenant_id, store_id),
        )

    def set_store_status(self, tenant_id: str, store_id: str, status: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_stores SET status = %s, version = version + 1, updated_at = %s "
            "WHERE tenant_id = %s AND id = %s",
            (status, now, tenant_id, store_id),
        )

    def create_department(
        self, department_id: str, tenant_id: str, organization_id: str, store_id: str | None,
        code: str, normalized_code: str, name: str, scope: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_departments "
            "(id, tenant_id, organization_id, store_id, code, normalized_code, name, scope, "
            "status, version, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', 1, %s, %s)",
            (department_id, tenant_id, organization_id, store_id, code, normalized_code,
             name, scope, now, now),
        )

    def update_department(
        self, tenant_id: str, department_id: str, organization_id: str, store_id: str | None,
        code: str, normalized_code: str, name: str, scope: str, now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenant_departments SET organization_id = %s, store_id = %s, code = %s, "
            "normalized_code = %s, name = %s, scope = %s, version = version + 1, updated_at = %s "
            "WHERE tenant_id = %s AND id = %s",
            (organization_id, store_id, code, normalized_code, name, scope, now, tenant_id, department_id),
        )

    def set_department_status(self, tenant_id: str, department_id: str, status: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_departments SET status = %s, version = version + 1, updated_at = %s "
            "WHERE tenant_id = %s AND id = %s",
            (status, now, tenant_id, department_id),
        )

    def organization_effective(self, tenant_id: str, organization_id: str) -> str:
        row = self._one(
            "SELECT organization.status AS organization_status, tenant.status AS tenant_status "
            "FROM tenant_organizations AS organization JOIN tenants AS tenant ON tenant.id = organization.tenant_id "
            "WHERE organization.tenant_id = %s AND organization.id = %s",
            (tenant_id, organization_id),
        )
        return "active" if row and row["organization_status"] == "active" and row["tenant_status"] in {"trial", "active"} else "disabled"

    def store_effective(self, tenant_id: str, organization_id: str, store_id: str) -> str:
        row = self._one(
            "SELECT organization.status AS organization_status, store_row.status AS store_status, "
            "tenant.status AS tenant_status FROM tenant_stores AS store_row "
            "JOIN tenant_organizations AS organization "
            "ON organization.tenant_id = store_row.tenant_id AND organization.id = store_row.organization_id "
            "JOIN tenants AS tenant ON tenant.id = store_row.tenant_id "
            "WHERE store_row.tenant_id = %s AND store_row.organization_id = %s AND store_row.id = %s",
            (tenant_id, organization_id, store_id),
        )
        return "active" if row and all((
            row["organization_status"] == "active", row["store_status"] == "active",
            row["tenant_status"] in {"trial", "active"},
        )) else "disabled"

    def department_effective(
        self, tenant_id: str, organization_id: str, store_id: str | None, department_id: str,
    ) -> str:
        row = self._one(
            "SELECT organization.status AS organization_status, store_row.status AS store_status, "
            "department.status AS department_status, tenant.status AS tenant_status "
            "FROM tenant_departments AS department "
            "JOIN tenant_organizations AS organization "
            "ON organization.tenant_id = department.tenant_id AND organization.id = department.organization_id "
            "LEFT JOIN tenant_stores AS store_row ON store_row.tenant_id = department.tenant_id "
            "AND store_row.organization_id = department.organization_id AND store_row.id = department.store_id "
            "JOIN tenants AS tenant ON tenant.id = department.tenant_id "
            "WHERE department.tenant_id = %s AND department.organization_id = %s "
            "AND department.id = %s AND (%s IS NULL OR department.store_id = %s)",
            (tenant_id, organization_id, department_id, store_id, store_id),
        )
        return "active" if row and all((
            row["organization_status"] == "active",
            row["store_status"] in {None, "active"},
            row["department_status"] == "active", row["tenant_status"] in {"trial", "active"},
        )) else "disabled"

    def list_members(self, tenant_id: str, query: str, status: str | None) -> list[dict]:
        conditions = ["member.tenant_id = %s"]
        parameters: list[Any] = [tenant_id]
        if query:
            conditions.append("(member.username LIKE %s OR member.display_name LIKE %s)")
            parameters.extend((f"%{query}%", f"%{query}%"))
        if status:
            conditions.append("member.status = %s")
            parameters.append(status)
        return self._all(
            "SELECT member.id, member.tenant_id, member.username, member.display_name, member.contact, "
            "member.status, member.version, member.is_initial_admin, invitation.id AS invitation_id, "
            "invitation.status AS invitation_status, "
            "invitation.expires_at AS invitation_expires_at, invitation.delivered_at, invitation.delivery_provider "
            "FROM tenant_members AS member LEFT JOIN tenant_invitations AS invitation ON invitation.id = ("
            "SELECT latest.id FROM tenant_invitations AS latest WHERE latest.tenant_id = member.tenant_id "
            "AND latest.member_id = member.id ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1) "
            f"WHERE {' AND '.join(conditions)} ORDER BY member.created_at, member.id",
            tuple(parameters),
        )

    def find_member(self, tenant_id: str, member_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT member.id, member.tenant_id, member.username, member.display_name, member.contact, "
            "member.status, member.version, member.is_initial_admin, invitation.id AS invitation_id, "
            "invitation.status AS invitation_status, "
            "invitation.expires_at AS invitation_expires_at, invitation.delivered_at, invitation.delivery_provider "
            "FROM tenant_members AS member LEFT JOIN tenant_invitations AS invitation ON invitation.id = ("
            "SELECT latest.id FROM tenant_invitations AS latest WHERE latest.tenant_id = member.tenant_id "
            "AND latest.member_id = member.id ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1) "
            "WHERE member.tenant_id = %s AND member.id = %s" + (" FOR UPDATE" if for_update else ""),
            (tenant_id, member_id),
        )

    def find_member_by_username(
        self, tenant_id: str, username: str, *, for_update: bool = False,
    ) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, username, display_name, contact, status, version, is_initial_admin "
            "FROM tenant_members WHERE tenant_id = %s AND username = %s"
            + (" FOR UPDATE" if for_update else ""),
            (tenant_id, username),
        )

    def insert_tenant_scope_grant(
        self, grant_id: str, tenant_id: str, member_id: str, role_id: str,
        valid_from: datetime, valid_until: datetime, now: datetime,
    ) -> bool:
        if self._one(
            "SELECT id FROM tenant_member_grants WHERE tenant_id = %s AND member_id = %s "
            "AND role_id = %s AND scope_type = 'tenant' AND status = 'active' "
            "AND valid_until > %s LIMIT 1",
            (tenant_id, member_id, role_id, now),
        ):
            return False
        self._write(
            "INSERT INTO tenant_member_grants "
            "(id, tenant_id, member_id, role_id, scope_type, scope_organization_id, scope_store_id, "
            "scope_department_id, status, valid_from, valid_until, granted_by, created_at) "
            "VALUES (%s, %s, %s, %s, 'tenant', NULL, NULL, NULL, 'active', %s, %s, NULL, %s)",
            (grant_id, tenant_id, member_id, role_id, valid_from, valid_until, now),
        )
        return True

    def member_scopes(self, tenant_id: str, member_id: str, now: datetime) -> list[dict]:
        return self._all(
            "SELECT DISTINCT grant_row.scope_type, grant_row.scope_organization_id, "
            "grant_row.scope_store_id, grant_row.scope_department_id, grant_row.role_id, "
            "role.name AS role_name, grant_row.role_version, grant_row.status "
            "FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id "
            "AND role.id = grant_row.role_id WHERE grant_row.tenant_id = %s "
            "AND grant_row.member_id = %s AND grant_row.status = 'active' "
            "AND grant_row.valid_from <= %s AND grant_row.valid_until > %s "
            "AND role.status = 'active' "
            "ORDER BY grant_row.scope_organization_id, grant_row.scope_store_id, "
            "grant_row.scope_department_id, grant_row.role_id",
            (tenant_id, member_id, now, now),
        )

    def create_member(
        self, member_id: str, tenant_id: str, username: str, display_name: str,
        contact: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_members "
            "(id, tenant_id, username, display_name, contact, status, version, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, 'invited', 1, %s, %s)",
            (member_id, tenant_id, username, display_name, contact, now, now),
        )

    def update_member(self, tenant_id: str, member_id: str, display_name: str, contact: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_members SET display_name = %s, contact = %s, version = version + 1, "
            "updated_at = %s WHERE tenant_id = %s AND id = %s",
            (display_name, contact, now, tenant_id, member_id),
        )

    def set_member_status(self, tenant_id: str, member_id: str, status: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_members SET status = %s, version = version + 1, "
            "auth_epoch = auth_epoch + 1, updated_at = %s WHERE tenant_id = %s AND id = %s",
            (status, now, tenant_id, member_id),
        )

    def bump_member_version(self, tenant_id: str, member_id: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_members SET version = version + 1, updated_at = %s "
            "WHERE tenant_id = %s AND id = %s",
            (now, tenant_id, member_id),
        )

    def create_grant(
        self, grant_id: str, tenant_id: str, member_id: str, role_id: str,
        organization_id: str | None, store_id: str | None, department_id: str | None,
        valid_until: datetime, granted_by: str, now: datetime,
        scope_type: str = "organization",
    ) -> None:
        self._write(
            "INSERT INTO tenant_member_grants "
            "(id, tenant_id, member_id, role_id, scope_type, scope_organization_id, scope_store_id, "
            "scope_department_id, status, valid_from, valid_until, granted_by, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s, NULL, %s)",
            (grant_id, tenant_id, member_id, role_id, scope_type, organization_id, store_id,
             department_id, now, valid_until, now),
        )

    def replace_grant(
        self, grant_id: str, tenant_id: str, member_id: str, role_id: str,
        organization_id: str | None, store_id: str | None, department_id: str | None,
        valid_until: datetime, now: datetime, scope_type: str = "organization",
    ) -> None:
        self._write(
            "UPDATE tenant_member_grants SET status = 'revoked' WHERE tenant_id = %s AND member_id = %s "
            "AND status = 'active'",
            (tenant_id, member_id),
        )
        self._write(
            "INSERT INTO tenant_member_grants "
            "(id, tenant_id, member_id, role_id, scope_type, scope_organization_id, scope_store_id, "
            "scope_department_id, status, valid_from, valid_until, granted_by, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s, NULL, %s)",
            (grant_id, tenant_id, member_id, role_id, scope_type, organization_id, store_id,
             department_id, now, valid_until, now),
        )

    def create_invitation(
        self, invitation_id: str, tenant_id: str, member_id: str, token_hash: bytes,
        expires_at: datetime, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_invitations "
            "(id, tenant_id, member_id, token_hash, status, issued_at, expires_at, created_at) "
            "VALUES (%s, %s, %s, %s, 'pending_delivery', %s, %s, %s)",
            (invitation_id, tenant_id, member_id, token_hash, now, expires_at, now),
        )

    def renew_invitation(
        self, invitation_id: str, token_hash: bytes, expires_at: datetime, now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenant_invitations SET token_hash = %s, status = 'pending_delivery', issued_at = %s, "
            "expires_at = %s, delivered_at = NULL, delivery_provider = NULL, used_at = NULL, "
            "accepted_at = NULL, revoked_at = NULL WHERE id = %s",
            (token_hash, now, expires_at, invitation_id),
        )

    def mark_invitation_delivered(
        self, invitation_id: str, delivered_at: datetime, provider: str,
    ) -> None:
        self._write(
            "UPDATE tenant_invitations SET status = 'pending', delivered_at = %s, "
            "delivery_provider = %s WHERE id = %s",
            (delivered_at, provider, invitation_id),
        )

    def upsert_invitation_outbox(
        self, outbox_id: str, tenant_id: str, invitation_id: str, provider: str,
        encrypted_token: bytes, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_invitation_outbox "
            "(id, tenant_id, invitation_id, provider, encrypted_token, status, attempts, "
            "next_attempt_at, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, 'pending', 0, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE provider = VALUES(provider), encrypted_token = VALUES(encrypted_token), "
            "status = 'pending', attempts = 0, next_attempt_at = VALUES(next_attempt_at), "
            "lease_until = NULL, lease_token = NULL, last_error = NULL, updated_at = VALUES(updated_at)",
            (outbox_id, tenant_id, invitation_id, provider, encrypted_token, now, now, now),
        )

    def find_invitation_outbox(self, invitation_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT outbox.id, outbox.tenant_id, outbox.invitation_id, outbox.provider, "
            "outbox.encrypted_token, outbox.status, outbox.attempts, outbox.next_attempt_at, "
            "outbox.lease_until, outbox.lease_token, outbox.last_error, member.username "
            "FROM tenant_invitation_outbox AS outbox "
            "JOIN tenant_members AS member ON member.tenant_id = outbox.tenant_id "
            "JOIN tenant_invitations AS invitation ON invitation.tenant_id = outbox.tenant_id "
            "AND invitation.id = outbox.invitation_id AND invitation.member_id = member.id "
            "WHERE outbox.invitation_id = %s"
            + (" FOR UPDATE" if for_update else ""),
            (invitation_id,),
        )

    def mark_outbox_processing(
        self, outbox_id: str, lease_until: datetime, lease_token: str, now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenant_invitation_outbox SET status = 'processing', attempts = attempts + 1, "
            "lease_until = %s, lease_token = %s, last_error = NULL, updated_at = %s WHERE id = %s",
            (lease_until, lease_token, now, outbox_id),
        )

    def mark_outbox_delivered(self, outbox_id: str, lease_token: str, now: datetime) -> bool:
        return self._write_count(
            "UPDATE tenant_invitation_outbox SET status = 'delivered', lease_until = NULL, "
            "lease_token = NULL, last_error = NULL, updated_at = %s "
            "WHERE id = %s AND status = 'processing' AND lease_token = %s",
            (now, outbox_id, lease_token),
        ) == 1

    def mark_outbox_retry(
        self, outbox_id: str, lease_token: str, error_code: str,
        next_attempt_at: datetime, now: datetime,
    ) -> bool:
        return self._write_count(
            "UPDATE tenant_invitation_outbox SET status = 'pending', lease_until = NULL, "
            "lease_token = NULL, next_attempt_at = %s, last_error = %s, updated_at = %s "
            "WHERE id = %s AND status = 'processing' AND lease_token = %s",
            (next_attempt_at, error_code[:255], now, outbox_id, lease_token),
        ) == 1

    def invitation_tenant_id(self, invitation_id: str) -> str | None:
        row = self._one(
            "SELECT tenant_id FROM tenant_invitations WHERE id = %s", (invitation_id,),
        )
        return row["tenant_id"] if row else None

    def latest_invitation_id(self, tenant_id: str, member_id: str) -> str | None:
        row = self._one(
            "SELECT id FROM tenant_invitations WHERE tenant_id = %s AND member_id = %s "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (tenant_id, member_id),
        )
        return row["id"] if row else None

    def tenant_access_window(self, tenant_id: str) -> dict | None:
        return self._one(
            "SELECT id, code, name, status, valid_from, valid_until FROM tenants WHERE id = %s",
            (tenant_id,),
        )

    def role_exists(self, tenant_id: str, role_id: str) -> dict | None:
        return self._one(
            "SELECT id, code FROM tenant_roles WHERE tenant_id = %s AND id = %s AND status = 'active'",
            (tenant_id, role_id),
        )

    def role_actions(self, tenant_id: str, role_id: str) -> set[str]:
        rows = self._all(
            "SELECT permission.code FROM tenant_roles AS role "
            "JOIN tenant_role_actions AS role_action "
            "ON role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE role.tenant_id = %s AND role.id = %s AND role.status = 'active'",
            (tenant_id, role_id),
        )
        return {row["code"] for row in rows}

    def member_active_role_codes(self, tenant_id: str, member_id: str, now: datetime) -> set[str]:
        rows = self._all(
            "SELECT DISTINCT role.code FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "WHERE grant_row.tenant_id = %s AND grant_row.member_id = %s AND grant_row.status = 'active' "
            "AND grant_row.valid_from <= %s AND grant_row.valid_until > %s AND role.status = 'active'",
            (tenant_id, member_id, now, now),
        )
        return {row["code"] for row in rows}

    def scope_chain_valid(self, tenant_id: str, organization_id: str, store_id: str | None, department_id: str | None) -> bool:
        row = self._one(
            "SELECT organization.id AS organization_id, store_row.id AS store_id, department.id AS department_id, "
            "department.store_id AS department_store_id "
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
        if row["department_id"] is None:
            return False
        return row["department_store_id"] == store_id

    def lock_tenant(self, tenant_id: str) -> dict | None:
        return self._one(
            "SELECT id, status, version FROM tenants WHERE id = %s FOR UPDATE",
            (tenant_id,),
        )

    def active_admin_grants(self, tenant_id: str, member_id: str, now: datetime) -> list[dict]:
        return self._all(
            "SELECT grant_row.role_id, grant_row.scope_type, grant_row.scope_organization_id, "
            "grant_row.scope_store_id, grant_row.scope_department_id, grant_row.valid_from, grant_row.valid_until "
            "FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "WHERE grant_row.tenant_id = %s AND grant_row.member_id = %s "
            "AND grant_row.status = 'active' AND grant_row.valid_from <= %s "
            "AND grant_row.valid_until > %s AND role.status = 'active' AND role.code = 'tenant_admin'",
            (tenant_id, member_id, now, now),
        )

    def count_other_admins(self, tenant_id: str, excluded_member_id: str, now: datetime) -> int:
        row = self._one(
            "SELECT COUNT(DISTINCT member.id) AS total FROM tenant_members AS member "
            "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
            "AND grant_row.member_id = member.id AND grant_row.status = 'active' "
            "AND grant_row.valid_from <= %s AND grant_row.valid_until > %s "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "WHERE member.tenant_id = %s AND member.id <> %s AND member.status = 'active' "
            "AND role.code = 'tenant_admin' AND role.status = 'active'",
            (now, now, tenant_id, excluded_member_id),
        )
        return int(row["total"])

    def overview_counts(self, tenant_id: str) -> dict:
        return self._one(
            "SELECT "
            "(SELECT COUNT(*) FROM tenant_organizations WHERE tenant_id = %s AND status = 'active') AS organizations, "
            "(SELECT COUNT(*) FROM tenant_stores WHERE tenant_id = %s AND status = 'active') AS stores, "
            "(SELECT COUNT(*) FROM tenant_departments WHERE tenant_id = %s AND status = 'active') AS departments, "
            "(SELECT COUNT(*) FROM tenant_members WHERE tenant_id = %s AND status = 'active') AS members",
            (tenant_id, tenant_id, tenant_id, tenant_id),
        )

    def begin_idempotency(
        self, record_id: str, tenant_id: str, actor_type: str, actor_member_id: str | None,
        actor_account_id: str | None, idempotency_key: str, operation: str, digest: bytes,
        now: datetime,
    ) -> dict:
        with self._connection.cursor() as cursor:
            inserted = cursor.execute(
                "INSERT INTO tenant_idempotency_keys "
                "(id, tenant_id, actor_type, actor_member_id, actor_account_id, idempotency_key, "
                "operation, request_digest, status, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'processing', %s) "
                "ON DUPLICATE KEY UPDATE id = id",
                (record_id, tenant_id, actor_type, actor_member_id, actor_account_id,
                 idempotency_key, operation, digest, now),
            )
        row = self._one(
            "SELECT id, operation, request_digest, status, response_status, response_body "
            "FROM tenant_idempotency_keys WHERE tenant_id = %s AND actor_type = %s "
            "AND actor_key = %s AND idempotency_key = %s FOR UPDATE",
            (tenant_id, actor_type, actor_member_id or actor_account_id, idempotency_key),
        )
        if row is None:
            raise RuntimeError("租户幂等记录写入失败")
        row["created"] = inserted == 1
        return row

    def idempotency_record(
        self, tenant_id: str, actor_type: str, actor_key: str, idempotency_key: str,
    ) -> dict | None:
        return self._one(
            "SELECT id FROM tenant_idempotency_keys WHERE tenant_id = %s AND actor_type = %s "
            "AND actor_key = %s AND idempotency_key = %s",
            (tenant_id, actor_type, actor_key, idempotency_key),
        )

    def complete_idempotency(self, record_id: str, response_status: int, body: dict, now: datetime) -> None:
        self._write(
            "UPDATE tenant_idempotency_keys SET status = 'completed', response_status = %s, "
            "response_body = %s, completed_at = %s WHERE id = %s",
            (response_status, json.dumps(body, ensure_ascii=False), now, record_id),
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
