import json
from datetime import date, datetime
from typing import Any

from pymysql.connections import Connection


_TENANT_COLUMNS = (
    "id, code, name, legal_name, subject_identifier, contact_name, contact_phone, "
    "valid_from, valid_until, status, version, created_by, created_at, updated_at"
)
_VISIBLE_TENANT = (
    "(EXISTS ("
    "SELECT 1 FROM platform_account_role_bindings AS global_binding "
    "JOIN platform_roles AS global_role ON global_role.id = global_binding.role_id "
    "JOIN platform_role_actions AS global_role_action ON global_role_action.role_id = global_role.id "
    "JOIN permission_actions AS global_action ON global_action.id = global_role_action.action_id "
    "WHERE global_binding.account_id = %(account_id)s AND global_binding.tenant_id IS NULL "
    "AND global_binding.status = 'active' AND global_role.status = 'active' "
    "AND global_binding.valid_from <= %(now)s "
    "AND (global_binding.valid_until IS NULL OR global_binding.valid_until > %(now)s) "
    "AND global_action.code = 'platform.tenant.read_all'"
    ") OR EXISTS ("
    "SELECT 1 FROM platform_account_role_bindings AS tenant_binding "
    "JOIN platform_roles AS tenant_role ON tenant_role.id = tenant_binding.role_id "
    "JOIN platform_role_actions AS tenant_role_action ON tenant_role_action.role_id = tenant_role.id "
    "JOIN permission_actions AS tenant_action ON tenant_action.id = tenant_role_action.action_id "
    "WHERE tenant_binding.account_id = %(account_id)s AND tenant_binding.tenant_id = t.id "
    "AND tenant_binding.status = 'active' AND tenant_role.status = 'active' "
    "AND tenant_binding.valid_from <= %(now)s "
    "AND (tenant_binding.valid_until IS NULL OR tenant_binding.valid_until > %(now)s) "
    "AND tenant_action.code = 'platform.tenant.read'"
    "))"
)


class TenantRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def begin_idempotency(
        self, record_id: str, account_id: str, idempotency_key: str,
        operation: str, request_digest: bytes, now: datetime,
    ) -> dict:
        self._write(
            "INSERT INTO platform_idempotency_records "
            "(id, account_id, idempotency_key, operation, request_digest, status, created_at) "
            "VALUES (%s, %s, %s, %s, %s, 'processing', %s) "
            "ON DUPLICATE KEY UPDATE id = id",
            (record_id, account_id, idempotency_key, operation, request_digest, now),
        )
        row = self._one(
            "SELECT id, operation, request_digest, status, response_status, response_body "
            "FROM platform_idempotency_records "
            "WHERE account_id = %s AND idempotency_key = %s FOR UPDATE",
            (account_id, idempotency_key),
        )
        if row is None:
            raise RuntimeError("幂等记录写入失败")
        return row

    def complete_idempotency(
        self, record_id: str, response_status: int, response_body: dict[str, Any], now: datetime,
    ) -> None:
        self._write(
            "UPDATE platform_idempotency_records "
            "SET status = 'completed', response_status = %s, response_body = %s, completed_at = %s "
            "WHERE id = %s",
            (response_status, json.dumps(response_body, ensure_ascii=False), now, record_id),
        )

    def create_tenant(
        self, tenant_id: str, code: str, normalized_code: str, name: str, legal_name: str,
        subject_identifier: str, normalized_subject_identifier: str, contact_name: str,
        contact_phone: str, valid_from: date, valid_until: date, creator_id: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenants "
            "(id, code, normalized_code, name, legal_name, subject_identifier, "
            "normalized_subject_identifier, contact_name, contact_phone, valid_from, valid_until, "
            "status, version, created_by, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', 1, %s, %s, %s)",
            (tenant_id, code, normalized_code, name, legal_name, subject_identifier,
             normalized_subject_identifier, contact_name, contact_phone, valid_from, valid_until,
             creator_id, now, now),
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

    def create_department(
        self, department_id: str, tenant_id: str, organization_id: str, store_id: str | None,
        code: str, normalized_code: str, name: str, scope: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_departments "
            "(id, tenant_id, organization_id, store_id, code, normalized_code, name, scope, "
            "status, version, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', 1, %s, %s)",
            (department_id, tenant_id, organization_id, store_id, code, normalized_code, name,
             scope, now, now),
        )

    def create_member(
        self, member_id: str, tenant_id: str, username: str, display_name: str,
        contact: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_members "
            "(id, tenant_id, username, display_name, contact, status, is_initial_admin, version, "
            "created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, 'invited', TRUE, 1, %s, %s)",
            (member_id, tenant_id, username, display_name, contact, now, now),
        )

    def create_tenant_admin_role(
        self, role_id: str, tenant_id: str, action_codes: tuple[str, ...], now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_roles "
            "(id, tenant_id, code, name, description, version, status, created_at, surface) "
            "VALUES (%s, %s, 'tenant_admin', '租户管理员', '开通时创建的租户管理角色', 1, 'active', %s, 'tenant_template')",
            (role_id, tenant_id, now),
        )
        placeholders = ", ".join(["%s"] * len(action_codes))
        self._write(
            "INSERT INTO tenant_role_actions (tenant_id, role_id, action_id) "
            f"SELECT %s, %s, id FROM permission_actions WHERE code IN ({placeholders})",
            (tenant_id, role_id, *action_codes),
        )
        self._write("SET SESSION group_concat_max_len = 1000000", ())
        self._write(
            "INSERT INTO role_versions "
            "(id, role_type, role_id, tenant_id, surface, version, code, name, description, "
            "status, actions_digest, created_by, created_at) "
            "SELECT UUID(), 'tenant', role.id, role.tenant_id, role.surface, role.version, "
            "role.code, role.name, role.description, role.status, "
            "UNHEX(SHA2(COALESCE(GROUP_CONCAT(action.id ORDER BY action.code SEPARATOR ','), ''), 256)), "
            "NULL, %s FROM tenant_roles AS role LEFT JOIN tenant_role_actions AS role_action "
            "ON role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id "
            "LEFT JOIN permission_actions AS action ON action.id = role_action.action_id "
            "WHERE role.tenant_id = %s AND role.id = %s GROUP BY role.id, role.tenant_id, "
            "role.surface, role.version, role.code, role.name, role.description, role.status "
            "ON DUPLICATE KEY UPDATE id = id",
            (now, tenant_id, role_id),
        )
        self._write(
            "INSERT IGNORE INTO role_version_actions "
            "(role_version_id, action_id, action_code, high_risk) "
            "SELECT version_row.id, action.id, action.code, action.is_high_risk "
            "FROM role_versions AS version_row JOIN tenant_role_actions AS role_action "
            "ON role_action.tenant_id = version_row.tenant_id AND role_action.role_id = version_row.role_id "
            "JOIN permission_actions AS action ON action.id = role_action.action_id "
            "WHERE version_row.role_type = 'tenant' AND version_row.tenant_id = %s "
            "AND version_row.role_id = %s",
            (tenant_id, role_id),
        )

    def create_member_grant(
        self, grant_id: str, tenant_id: str, member_id: str, role_id: str,
        organization_id: str, valid_until: datetime, granted_by: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_member_grants "
            "(id, tenant_id, member_id, role_id, scope_type, scope_organization_id, status, "
            "valid_from, valid_until, granted_by, created_at) "
            "VALUES (%s, %s, %s, %s, 'tenant', NULL, 'active', %s, %s, %s, %s)",
            (grant_id, tenant_id, member_id, role_id, now, valid_until, granted_by, now),
        )

    def create_invitation(
        self, invitation_id: str, tenant_id: str, member_id: str,
        expires_at: datetime, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO tenant_invitations "
            "(id, tenant_id, member_id, status, expires_at, created_at) "
            "VALUES (%s, %s, %s, 'pending_delivery', %s, %s)",
            (invitation_id, tenant_id, member_id, expires_at, now),
        )

    def audit(
        self, request_id: str, actor_account_id: str, tenant_id: str | None, action: str,
        target_type: str, target_id: str, outcome: str, now: datetime, *, reason: str | None = None,
        before: dict[str, Any] | None = None, after: dict[str, Any] | None = None,
    ) -> None:
        self._write(
            "INSERT INTO audit_events "
            "(request_id, actor_account_id, tenant_id, action, target_type, target_id, outcome, "
            "reason, before_data, after_data, happened_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (request_id, actor_account_id, tenant_id, action, target_type, target_id, outcome,
             reason,
             json.dumps(before, ensure_ascii=False) if before is not None else None,
             json.dumps(after, ensure_ascii=False) if after is not None else None,
             now),
        )

    def find_tenant(self, tenant_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            f"SELECT {_TENANT_COLUMNS} FROM tenants WHERE id = %s" + (" FOR UPDATE" if for_update else ""),
            (tenant_id,),
        )

    def find_tenant_by_normalized_code(self, normalized_code: str) -> dict | None:
        return self._one(
            f"SELECT {_TENANT_COLUMNS} FROM tenants WHERE normalized_code = %s",
            (normalized_code,),
        )

    def list_tenants(
        self, account_id: str, now: datetime, query: str, status: str | None,
        page: int, page_size: int,
    ) -> tuple[list[dict], int]:
        conditions = [_VISIBLE_TENANT]
        parameters: dict[str, Any] = {"account_id": account_id, "now": now}
        if query:
            conditions.append(
                "(t.name LIKE %(query)s OR t.normalized_code LIKE %(normalized_query)s "
                "OR t.normalized_subject_identifier LIKE %(normalized_query)s)"
            )
            parameters["query"] = f"%{query}%"
            parameters["normalized_query"] = f"%{query.upper()}%"
        if status:
            conditions.append("t.status = %(status)s")
            parameters["status"] = status
        where = " AND ".join(conditions)
        total_row = self._one(f"SELECT COUNT(*) AS total FROM tenants AS t WHERE {where}", parameters)
        parameters.update({"limit": page_size, "offset": (page - 1) * page_size})
        rows = self._all(
            f"SELECT {_TENANT_COLUMNS} FROM tenants AS t WHERE {where} "
            "ORDER BY t.created_at DESC, t.id DESC LIMIT %(limit)s OFFSET %(offset)s",
            parameters,
        )
        return rows, int(total_row["total"] if total_row else 0)

    def platform_overview(self, account_id: str, now: datetime) -> dict:
        row = self._one(
            "SELECT COUNT(*) AS tenants, "
            "COALESCE(SUM(t.status = 'trial'), 0) AS trial_tenants, "
            "COALESCE(SUM(t.status = 'active'), 0) AS active_tenants, "
            "COALESCE(SUM((SELECT COUNT(*) FROM tenant_organizations AS organization "
            "WHERE organization.tenant_id = t.id AND organization.status = 'active')), 0) AS organizations, "
            "COALESCE(SUM((SELECT COUNT(*) FROM tenant_stores AS store_row "
            "WHERE store_row.tenant_id = t.id AND store_row.status = 'active')), 0) AS stores, "
            "COALESCE(SUM((SELECT COUNT(*) FROM tenant_departments AS department "
            "WHERE department.tenant_id = t.id AND department.status = 'active')), 0) AS departments, "
            "COALESCE(SUM((SELECT COUNT(*) FROM tenant_members AS member "
            "WHERE member.tenant_id = t.id AND member.status = 'active')), 0) AS members "
            f"FROM tenants AS t WHERE {_VISIBLE_TENANT}",
            {"account_id": account_id, "now": now},
        )
        return row

    def list_organizations(self, tenant_id: str) -> list[dict]:
        return self._all(
            "SELECT id, code, name, status, version FROM tenant_organizations "
            "WHERE tenant_id = %s ORDER BY created_at, id",
            (tenant_id,),
        )

    def list_stores(self, tenant_id: str) -> list[dict]:
        return self._all(
            "SELECT id, organization_id, code, name, status, version, address, confirmed_by "
            "FROM tenant_stores WHERE tenant_id = %s ORDER BY created_at, id",
            (tenant_id,),
        )

    def list_departments(self, tenant_id: str) -> list[dict]:
        return self._all(
            "SELECT id, organization_id, store_id, code, name, scope, status, version "
            "FROM tenant_departments WHERE tenant_id = %s ORDER BY created_at, id",
            (tenant_id,),
        )

    def list_members(self, tenant_id: str) -> list[dict]:
        return self._all(
            "SELECT member.id, member.username, member.display_name, member.contact, member.status, "
            "invitation.id AS invitation_id, invitation.status AS invitation_status, "
            "invitation.expires_at AS invitation_expires_at "
            "FROM tenant_members AS member "
            "LEFT JOIN tenant_invitations AS invitation ON invitation.id = ("
            "SELECT latest.id FROM tenant_invitations AS latest "
            "WHERE latest.tenant_id = member.tenant_id AND latest.member_id = member.id "
            "ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1"
            ") WHERE member.tenant_id = %s ORDER BY member.created_at, member.id",
            (tenant_id,),
        )

    def update_tenant(
        self, tenant_id: str, data: dict[str, Any], now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenants SET legal_name = %s, subject_identifier = %s, "
            "normalized_subject_identifier = %s, contact_name = %s, contact_phone = %s, "
            "valid_from = %s, valid_until = %s, version = version + 1, updated_at = %s "
            "WHERE id = %s",
            (data["legal_name"], data["subject_identifier"], data["normalized_subject_identifier"],
             data["contact_name"], data["contact_phone"], data["valid_from"], data["valid_until"],
             now, tenant_id),
        )

    def update_status(self, tenant_id: str, status: str, now: datetime) -> None:
        self._write(
            "UPDATE tenants SET status = %s, version = version + 1, updated_at = %s WHERE id = %s",
            (status, now, tenant_id),
        )

    def lock_invitation(self, invitation_id: str) -> dict | None:
        return self._one(
            "SELECT invitation.id, invitation.tenant_id, invitation.member_id, invitation.status, "
            "invitation.expires_at, member.username, member.status AS member_status, "
"tenant.code AS tenant_code, tenant.name AS tenant_name "
            "FROM tenant_invitations AS invitation "
            "JOIN tenant_members AS member "
            "ON member.tenant_id = invitation.tenant_id AND member.id = invitation.member_id "
            "JOIN tenants AS tenant ON tenant.id = invitation.tenant_id "
            "WHERE invitation.id = %s FOR UPDATE",
            (invitation_id,),
        )

    def issue_invitation(
        self, invitation_id: str, token_hash: bytes, expires_at: datetime, now: datetime,
        delivery_note: str | None,
    ) -> None:
        self._write(
            "UPDATE tenant_invitations SET token_hash = %s, status = 'pending', issued_at = %s, "
            "expires_at = %s, delivered_at = %s, delivery_provider = 'controlled-cli', "
            "delivery_note = %s WHERE id = %s",
            (token_hash, now, expires_at, now, delivery_note, invitation_id),
        )

    def _one(self, sql: str, parameters: dict | tuple) -> dict | None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def _all(self, sql: str, parameters: dict | tuple) -> list[dict]:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)