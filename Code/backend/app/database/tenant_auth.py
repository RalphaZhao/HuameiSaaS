from datetime import datetime
from typing import Any

from pymysql.connections import Connection


class TenantAuthRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock_login_limit(self, login_key: bytes, now: datetime) -> dict:
        self._write(
            "INSERT INTO tenant_login_limits (login_key, window_started_at, failure_count) VALUES (%s, %s, 0) "
            "ON DUPLICATE KEY UPDATE failure_count = failure_count",
            (login_key, now),
        )
        return self._one(
            "SELECT window_started_at, failure_count, locked_until FROM tenant_login_limits "
            "WHERE login_key = %s FOR UPDATE",
            (login_key,),
        )

    def save_login_limit(
        self, login_key: bytes, start: datetime, count: int,
        locked_until: datetime | None = None,
    ) -> None:
        self._write(
            "UPDATE tenant_login_limits SET window_started_at = %s, failure_count = %s, "
            "locked_until = %s WHERE login_key = %s",
            (start, count, locked_until, login_key),
        )

    def find_login_member(self, tenant_code: str, username: str) -> dict | None:
        return self._one(
            "SELECT tenant.id AS tenant_id, tenant.code AS tenant_code, tenant.name AS tenant_name, "
            "tenant.status AS tenant_status, tenant.valid_from, tenant.valid_until, "
            "member.id AS member_id, member.username, member.display_name, member.contact, "
            "member.password_hash, member.status AS member_status, member.version AS member_version, "
            "member.auth_epoch AS member_auth_epoch "
            "FROM tenants AS tenant JOIN tenant_members AS member ON member.tenant_id = tenant.id "
            "WHERE tenant.normalized_code = %s AND member.username = %s FOR UPDATE",
            (tenant_code, username),
        )

    def find_session_member(self, tenant_id: str, member_id: str) -> dict | None:
        return self._one(
            "SELECT member.id AS member_id, member.tenant_id AS tenant_id, member.username, "
            "member.display_name, member.contact, member.status, member.version, member.auth_epoch, "
            "tenant.code AS tenant_code, tenant.name AS tenant_name, "
            "tenant.status AS tenant_status, tenant.valid_from, tenant.valid_until "
            "FROM tenant_members AS member JOIN tenants AS tenant ON tenant.id = member.tenant_id "
            "WHERE member.tenant_id = %s AND member.id = %s",
            (tenant_id, member_id),
        )

    def create_session(
        self, session_id: str, tenant_id: str, member_id: str, token_hash: bytes,
        user_agent: str | None, now: datetime, expires_at: datetime, auth_epoch: int,
        policy_version: int,
    ) -> None:
        self._write(
            "INSERT INTO tenant_sessions "
            "(id, tenant_id, member_id, token_hash, user_agent, created_at, last_seen_at, expires_at, "
            "auth_epoch, policy_version) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (session_id, tenant_id, member_id, token_hash, user_agent, now, now, expires_at,
             auth_epoch, policy_version),
        )

    def find_session_owner(self, token_hash: bytes) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, member_id FROM tenant_sessions WHERE token_hash = %s",
            (token_hash,),
        )

    def find_session(self, session_id: str) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, member_id, last_seen_at, expires_at, revoked_at "
            "FROM tenant_sessions WHERE id = %s",
            (session_id,),
        )

    def find_owned_session(self, tenant_id: str, member_id: str, session_id: str) -> dict | None:
        return self._one(
            "SELECT id, tenant_id, member_id, created_at, last_seen_at, expires_at, revoked_at, "
            "auth_epoch, policy_version FROM tenant_sessions "
            "WHERE tenant_id = %s AND member_id = %s AND id = %s",
            (tenant_id, member_id, session_id),
        )

    def touch_session(self, session_id: str, now: datetime) -> None:
        self._write("UPDATE tenant_sessions SET last_seen_at = %s WHERE id = %s", (now, session_id))

    def list_sessions(self, tenant_id: str, member_id: str, now: datetime, idle_since: datetime) -> list[dict]:
        return self._all(
            "SELECT id, created_at, last_seen_at, expires_at, user_agent, policy_version "
            "FROM tenant_sessions WHERE tenant_id = %s AND member_id = %s "
            "AND revoked_at IS NULL AND last_seen_at > %s "
            "ORDER BY last_seen_at DESC, id DESC",
            (tenant_id, member_id, idle_since),
        )

    def revoke_session(self, session_id: str, now: datetime) -> None:
        self._write("UPDATE tenant_sessions SET revoked_at = %s WHERE id = %s", (now, session_id))

    def revoke_member_sessions(self, tenant_id: str, member_id: str, now: datetime) -> None:
        self._write(
            "UPDATE tenant_sessions SET revoked_at = %s "
            "WHERE tenant_id = %s AND member_id = %s AND revoked_at IS NULL",
            (now, tenant_id, member_id),
        )

    def resolve_actions(self, tenant_id: str, member_id: str, now: datetime) -> set[str]:
        rows = self._all(
            "SELECT DISTINCT permission.code "
            "FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "JOIN tenant_role_actions AS role_action "
            "ON role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "LEFT JOIN tenant_organizations AS organization "
            "ON organization.tenant_id = grant_row.tenant_id AND organization.id = grant_row.scope_organization_id "
            "LEFT JOIN tenant_stores AS store_row "
            "ON store_row.tenant_id = grant_row.tenant_id "
            "AND store_row.organization_id = grant_row.scope_organization_id "
            "AND store_row.id = grant_row.scope_store_id "
            "LEFT JOIN tenant_departments AS department "
            "ON department.tenant_id = grant_row.tenant_id "
            "AND department.organization_id = grant_row.scope_organization_id "
            "AND department.id = grant_row.scope_department_id "
            "WHERE grant_row.tenant_id = %s AND grant_row.member_id = %s "
            "AND grant_row.status = 'active' AND grant_row.valid_from <= %s "
            "AND grant_row.valid_until > %s AND role.status = 'active' "
            "AND (grant_row.scope_type = 'tenant' OR (organization.status = 'active' "
            "AND (store_row.id IS NULL OR store_row.status = 'active') "
            "AND (department.id IS NULL OR department.status = 'active')))",
            (tenant_id, member_id, now, now),
        )
        return {row["code"] for row in rows}

    def visible_scopes(self, tenant_id: str, member_id: str, now: datetime) -> list[dict]:
        return self._all(
            "SELECT DISTINCT grant_row.scope_type, grant_row.scope_organization_id, "
            "grant_row.scope_store_id, grant_row.scope_department_id, grant_row.role_id, "
            "role.name AS role_name, grant_row.role_version, grant_row.status "
            "FROM tenant_member_grants AS grant_row "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "LEFT JOIN tenant_organizations AS organization "
            "ON organization.tenant_id = grant_row.tenant_id AND organization.id = grant_row.scope_organization_id "
            "LEFT JOIN tenant_stores AS store_row "
            "ON store_row.tenant_id = grant_row.tenant_id "
            "AND store_row.organization_id = grant_row.scope_organization_id "
            "AND store_row.id = grant_row.scope_store_id "
            "LEFT JOIN tenant_departments AS department "
            "ON department.tenant_id = grant_row.tenant_id "
            "AND department.organization_id = grant_row.scope_organization_id "
            "AND department.id = grant_row.scope_department_id "
            "WHERE grant_row.tenant_id = %s AND grant_row.member_id = %s "
            "AND grant_row.status = 'active' AND grant_row.valid_from <= %s "
            "AND grant_row.valid_until > %s AND role.status = 'active' "
            "AND (grant_row.scope_type = 'tenant' OR (organization.status = 'active' "
            "AND (store_row.id IS NULL OR store_row.status = 'active') "
            "AND (department.id IS NULL OR department.status = 'active'))) "
            "ORDER BY grant_row.scope_organization_id, grant_row.scope_store_id, grant_row.scope_department_id",
            (tenant_id, member_id, now, now),
        )

    def find_invitation_by_hash(self, token_hash: bytes) -> dict | None:
        return self._one(
            "SELECT invitation.id, invitation.tenant_id, invitation.member_id, invitation.status, "
            "invitation.expires_at, invitation.used_at, invitation.revoked_at, "
            "member.username, member.display_name, member.status AS member_status, "
            "member.auth_epoch AS member_auth_epoch, "
            "tenant.code AS tenant_code, tenant.name AS tenant_name, tenant.status AS tenant_status "
            "FROM tenant_invitations AS invitation "
            "JOIN tenant_members AS member "
            "ON member.tenant_id = invitation.tenant_id AND member.id = invitation.member_id "
            "JOIN tenants AS tenant ON tenant.id = invitation.tenant_id "
            "WHERE invitation.token_hash = %s FOR UPDATE",
            (token_hash,),
        )

    def activate_invitation(
        self, invitation_id: str, tenant_id: str, member_id: str,
        password_hash: str, now: datetime,
    ) -> None:
        self._write(
            "UPDATE tenant_members SET password_hash = %s, status = 'active', "
            "version = version + 1, updated_at = %s WHERE tenant_id = %s AND id = %s",
            (password_hash, now, tenant_id, member_id),
        )
        self._write(
            "UPDATE tenant_invitations SET status = 'accepted', used_at = %s, accepted_at = %s "
            "WHERE id = %s",
            (now, now, invitation_id),
        )

    def audit(
        self, request_id: str, actor_type: str, actor_member_id: str | None,
        actor_account_id: str | None, tenant_id: str | None, action: str,
        target_type: str, target_id: str, outcome: str, now: datetime, *,
        reason: str | None = None, before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None, role_versions: list[int] | None = None,
        authorization_snapshot: dict[str, Any] | None = None,
        policy_version: int | None = None,
    ) -> None:
        import json
        snapshot_status = (
            "missing" if before is None and after is None
            else "partial" if before is None or after is None else "complete"
        )
        self._write(
            "INSERT INTO audit_events "
            "(request_id, actor_type, actor_member_id, actor_account_id, tenant_id, action, "
            "target_type, target_id, outcome, reason, before_data, after_data, happened_at, "
            "snapshot_status, role_versions, authorization_snapshot, policy_version) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (request_id, actor_type, actor_member_id, actor_account_id, tenant_id, action,
             target_type, target_id, outcome, reason,
             json.dumps(before, ensure_ascii=False) if before is not None else None,
             json.dumps(after, ensure_ascii=False) if after is not None else None, now,
             snapshot_status,
             json.dumps(role_versions, ensure_ascii=False) if role_versions is not None else None,
             json.dumps(authorization_snapshot, ensure_ascii=False)
             if authorization_snapshot is not None else None,
             policy_version),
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