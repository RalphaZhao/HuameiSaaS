import hashlib
from datetime import datetime
from typing import Any
from uuid import uuid4

from pymysql.connections import Connection


PLATFORM_BUILT_INS = {"platform_admin", "platform_operator", "platform_viewer", "platform_auditor"}
TENANT_BUILT_INS = {"tenant_admin"}


class AccessGovernanceRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def actions(self, surface: str) -> list[dict]:
        if surface == "platform":
            return self._all(
                "SELECT code, name, description, scope_kind, is_high_risk FROM permission_actions "
                "WHERE scope_kind = 'platform' OR code IN "
                "('tenant.member.grant.read', 'tenant.member.grant.manage') "
                "ORDER BY is_high_risk DESC, code",
                (),
            )
        return self._all(
            "SELECT code, name, description, scope_kind, is_high_risk FROM permission_actions "
            "WHERE scope_kind = 'tenant' OR code LIKE 'access.%%' ORDER BY is_high_risk DESC, code",
            (),
        )

    def roles(
        self, surface: str | None, tenant_ids: set[str] | None, query: str, status: str | None,
        now: datetime,
    ) -> list[dict]:
        if surface == "platform":
            conditions = ["1 = 1"]
            parameters: list[Any] = []
            if query:
                conditions.append("(role.code LIKE %s OR role.name LIKE %s)")
                parameters.extend((f"%{query}%", f"%{query}%"))
            if status:
                conditions.append("role.status = %s")
                parameters.append(status)
            rows = self._all(
                "SELECT role.id, role.code, role.name, role.description, 'platform' AS surface, "
                "NULL AS tenant_id, NULL AS tenant_name, role.status, role.version, role.created_at, "
                "(SELECT COUNT(DISTINCT binding.account_id) FROM platform_account_role_bindings AS binding "
                " WHERE binding.role_id = role.id AND binding.status = 'active' "
                " AND binding.valid_from <= %s AND (binding.valid_until IS NULL OR binding.valid_until > %s)) "
                "AS affected_member_count FROM platform_roles AS role WHERE " + " AND ".join(conditions) +
                " ORDER BY role.created_at, role.id",
                (now, now, *parameters),
            )
        else:
            conditions = ["1 = 1"]
            parameters: list[Any] = []
            if surface and surface != "tenant":
                conditions.append("role.surface = %s")
                parameters.append(surface)
            if tenant_ids is not None:
                if not tenant_ids:
                    return []
                placeholders = ", ".join(["%s"] * len(tenant_ids))
                conditions.append(f"role.tenant_id IN ({placeholders})")
                parameters.extend(sorted(tenant_ids))
            if query:
                conditions.append("(role.code LIKE %s OR role.name LIKE %s)")
                parameters.extend((f"%{query}%", f"%{query}%"))
            if status:
                conditions.append("role.status = %s")
                parameters.append(status)
            rows = self._all(
                "SELECT role.id, role.code, role.name, role.description, role.surface, "
                "role.tenant_id, tenant.name AS tenant_name, role.status, role.version, role.created_at, "
                "(SELECT COUNT(DISTINCT grant_row.member_id) FROM tenant_member_grants AS grant_row "
                " JOIN tenant_members AS member ON member.tenant_id = grant_row.tenant_id "
                " AND member.id = grant_row.member_id "
                " WHERE grant_row.tenant_id = role.tenant_id AND grant_row.role_id = role.id "
                " AND grant_row.status = 'active' AND grant_row.valid_from <= %s "
                " AND grant_row.valid_until > %s AND member.status = 'active') AS affected_member_count "
                "FROM tenant_roles AS role JOIN tenants AS tenant ON tenant.id = role.tenant_id "
                "WHERE " + " AND ".join(conditions) + " ORDER BY role.created_at, role.id",
                (now, now, *parameters),
            )
        for row in rows:
            row["action_codes"] = self.role_action_codes(
                "platform" if surface == "platform" else "tenant", row["id"], row["tenant_id"],
            )
        return rows

    def find_role(self, role_id: str, now: datetime, *, for_update: bool = False) -> dict | None:
        platform = self._one(
            "SELECT role.id, role.code, role.name, role.description, 'platform' AS surface, "
            "NULL AS tenant_id, NULL AS tenant_name, role.status, role.version, role.created_at, "
            "(SELECT COUNT(DISTINCT binding.account_id) FROM platform_account_role_bindings AS binding "
            " WHERE binding.role_id = role.id AND binding.status = 'active' "
            " AND binding.valid_from <= %s AND (binding.valid_until IS NULL OR binding.valid_until > %s)) "
            "AS affected_member_count FROM platform_roles AS role WHERE role.id = %s"
            + (" FOR UPDATE" if for_update else ""),
            (now, now, role_id),
        )
        if platform:
            platform["role_type"] = "platform"
            platform["action_codes"] = self.role_action_codes("platform", role_id, None)
            return platform
        tenant = self._one(
            "SELECT role.id, role.code, role.name, role.description, role.surface, role.tenant_id, "
            "tenant.name AS tenant_name, role.status, role.version, role.created_at, "
            "(SELECT COUNT(DISTINCT grant_row.member_id) FROM tenant_member_grants AS grant_row "
            " JOIN tenant_members AS member ON member.tenant_id = grant_row.tenant_id "
            " AND member.id = grant_row.member_id WHERE grant_row.tenant_id = role.tenant_id "
            " AND grant_row.role_id = role.id AND grant_row.status = 'active' "
            " AND grant_row.valid_from <= %s AND grant_row.valid_until > %s "
            " AND member.status = 'active') AS affected_member_count "
            "FROM tenant_roles AS role JOIN tenants AS tenant ON tenant.id = role.tenant_id "
            "WHERE role.id = %s" + (" FOR UPDATE" if for_update else ""),
            (now, now, role_id),
        )
        if tenant:
            tenant["role_type"] = "tenant"
            tenant["action_codes"] = self.role_action_codes(
                "tenant", role_id, tenant["tenant_id"],
            )
        return tenant

    def role_action_codes(self, role_type: str, role_id: str, tenant_id: str | None) -> list[str]:
        if role_type == "platform":
            rows = self._all(
                "SELECT action.code FROM platform_role_actions AS role_action "
                "JOIN permission_actions AS action ON action.id = role_action.action_id "
                "WHERE role_action.role_id = %s ORDER BY action.code",
                (role_id,),
            )
        else:
            rows = self._all(
                "SELECT action.code FROM tenant_role_actions AS role_action "
                "JOIN permission_actions AS action ON action.id = role_action.action_id "
                "WHERE role_action.tenant_id = %s AND role_action.role_id = %s ORDER BY action.code",
                (tenant_id, role_id),
            )
        return [row["code"] for row in rows]

    def action_rows(self, codes: list[str]) -> list[dict]:
        codes = sorted(set(codes))
        if not codes:
            return []
        placeholders = ", ".join(["%s"] * len(codes))
        return self._all(
            f"SELECT id, code, name, description, scope_kind, is_high_risk FROM permission_actions "
            f"WHERE code IN ({placeholders}) ORDER BY code",
            tuple(codes),
        )

    def tenant_exists(self, tenant_id: str) -> bool:
        return self._one("SELECT id FROM tenants WHERE id = %s", (tenant_id,)) is not None

    def role_code_exists(self, surface: str, tenant_id: str | None, code: str, exclude_id: str | None = None) -> bool:
        if surface == "platform":
            row = self._one(
                "SELECT id FROM platform_roles WHERE code = %s AND (%s IS NULL OR id <> %s)",
                (code, exclude_id, exclude_id),
            )
        else:
            row = self._one(
                "SELECT id FROM tenant_roles WHERE tenant_id = %s AND code = %s "
                "AND (%s IS NULL OR id <> %s)",
                (tenant_id, code, exclude_id, exclude_id),
            )
        return row is not None

    def create_role(
        self, role_id: str, code: str, name: str, description: str, surface: str,
        tenant_id: str | None, actor_id: str, now: datetime,
    ) -> None:
        if surface == "platform":
            self._write(
                "INSERT INTO platform_roles (id, code, name, description, version, status, created_at) "
                "VALUES (%s, %s, %s, %s, 1, 'active', %s)",
                (role_id, code, name, description, now),
            )
        else:
            self._write(
                "INSERT INTO tenant_roles (id, tenant_id, code, name, description, version, status, "
                "created_at, surface) VALUES (%s, %s, %s, %s, %s, 1, 'active', %s, %s)",
                (role_id, tenant_id, code, name, description, now, surface),
            )

    def update_role(
        self, role_type: str, tenant_id: str | None, role_id: str, code: str, name: str,
        description: str, now: datetime,
    ) -> None:
        if role_type == "platform":
            self._write(
                "UPDATE platform_roles SET code = %s, name = %s, description = %s, "
                "version = version + 1 WHERE id = %s",
                (code, name, description, role_id),
            )
        else:
            self._write(
                "UPDATE tenant_roles SET code = %s, name = %s, description = %s, "
                "version = version + 1 WHERE tenant_id = %s AND id = %s",
                (code, name, description, tenant_id, role_id),
            )

    def set_role_status(
        self, role_type: str, tenant_id: str | None, role_id: str, status: str,
    ) -> None:
        if role_type == "platform":
            self._write(
                "UPDATE platform_roles SET status = %s, version = version + 1 WHERE id = %s",
                (status, role_id),
            )
        else:
            self._write(
                "UPDATE tenant_roles SET status = %s, version = version + 1 "
                "WHERE tenant_id = %s AND id = %s",
                (status, tenant_id, role_id),
            )

    def replace_role_actions(
        self, role_type: str, tenant_id: str | None, role_id: str, actions: list[dict],
    ) -> None:
        if role_type == "platform":
            self._write("DELETE FROM platform_role_actions WHERE role_id = %s", (role_id,))
            for action in actions:
                self._write(
                    "INSERT INTO platform_role_actions (role_id, action_id) VALUES (%s, %s)",
                    (role_id, action["id"]),
                )
        else:
            self._write(
                "DELETE FROM tenant_role_actions WHERE tenant_id = %s AND role_id = %s",
                (tenant_id, role_id),
            )
            for action in actions:
                self._write(
                    "INSERT INTO tenant_role_actions (tenant_id, role_id, action_id) VALUES (%s, %s, %s)",
                    (tenant_id, role_id, action["id"]),
                )

    def snapshot_role(
        self, role_type: str, tenant_id: str | None, role_id: str, surface: str,
        code: str, name: str, description: str, status: str, version: int,
        actions: list[dict], actor_id: str, now: datetime,
    ) -> None:
        digest = hashlib.sha256(",".join(action["id"] for action in actions).encode("ascii")).digest()
        role_version_id = str(uuid4())
        self._write(
            "INSERT INTO role_versions (id, role_type, role_id, tenant_id, surface, version, code, "
            "name, description, status, actions_digest, created_by, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (role_version_id, role_type, role_id, tenant_id, surface, version, code, name,
             description, status, digest, actor_id, now),
        )
        for action in actions:
            self._write(
                "INSERT INTO role_version_actions "
                "(role_version_id, action_id, action_code, high_risk) VALUES (%s, %s, %s, %s)",
                (role_version_id, action["id"], action["code"], bool(action["is_high_risk"])),
            )

    def versions(self, role_type: str, role_id: str) -> list[dict]:
        rows = self._all(
            "SELECT id, role_id, surface, version, code, name, description, status, created_at "
            "FROM role_versions WHERE role_type = %s AND role_id = %s ORDER BY version DESC",
            (role_type, role_id),
        )
        for row in rows:
            row["action_codes"] = [
                action["action_code"] for action in self._all(
                    "SELECT action_code FROM role_version_actions WHERE role_version_id = %s "
                    "ORDER BY action_code",
                    (row["id"],),
                )
            ]
        return rows

    def sync_current_role_version(
        self, role_type: str, tenant_id: str | None, role_id: str, version: int,
    ) -> None:
        if role_type == "platform":
            self._write(
                "UPDATE platform_account_role_bindings SET role_version = %s "
                "WHERE role_id = %s AND status = 'active'",
                (version, role_id),
            )
            self._write(
                "UPDATE platform_accounts AS account JOIN platform_account_role_bindings AS binding "
                "ON binding.account_id = account.id SET account.auth_epoch = account.auth_epoch + 1 "
                "WHERE binding.role_id = %s AND binding.status = 'active'",
                (role_id,),
            )
        else:
            self._write(
                "UPDATE tenant_member_grants SET role_version = %s "
                "WHERE tenant_id = %s AND role_id = %s AND status = 'active'",
                (version, tenant_id, role_id),
            )
            self._write(
                "UPDATE tenant_members AS member JOIN tenant_member_grants AS grant_row "
                "ON grant_row.tenant_id = member.tenant_id AND grant_row.member_id = member.id "
                "SET member.auth_epoch = member.auth_epoch + 1 "
                "WHERE grant_row.tenant_id = %s AND grant_row.role_id = %s AND grant_row.status = 'active'",
                (tenant_id, role_id),
            )

    def role_members(self, role_type: str, tenant_id: str | None, role_id: str, now: datetime) -> list[dict]:
        if role_type == "platform":
            return self._all(
                "SELECT account.id, NULL AS member_id, account.id AS account_id, 'platform_account' "
                "AS subject_type, account.username, account.display_name, account.status, "
                "account.auth_epoch, binding.role_version FROM platform_accounts AS account "
                "JOIN platform_account_role_bindings AS binding ON binding.account_id = account.id "
                "WHERE binding.role_id = %s AND binding.status = 'active' AND binding.valid_from <= %s "
                "AND (binding.valid_until IS NULL OR binding.valid_until > %s) "
                "ORDER BY account.created_at, account.id",
                (role_id, now, now),
            )
        return self._all(
            "SELECT member.id, member.id AS member_id, NULL AS account_id, 'tenant_member' AS subject_type, "
            "member.username, member.display_name, member.status, member.auth_epoch, "
            "MAX(grant_row.role_version) AS role_version FROM tenant_members AS member "
            "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
            "AND grant_row.member_id = member.id WHERE grant_row.tenant_id = %s AND grant_row.role_id = %s "
            "AND grant_row.status = 'active' AND grant_row.valid_from <= %s AND grant_row.valid_until > %s "
            "GROUP BY member.id, member.tenant_id, member.username, member.display_name, member.status, "
            "member.auth_epoch ORDER BY member.created_at, member.id",
            (tenant_id, role_id, now, now),
        )

    def tenant_role_member_rows(
        self, tenant_id: str, role_id: str, now: datetime,
    ) -> list[dict]:
        return self._all(
            "SELECT member.id, member.id AS member_id, NULL AS account_id, "
            "'tenant_member' AS subject_type, member.username, member.display_name, "
            "member.status, member.auth_epoch, grant_row.role_version, grant_row.scope_type, "
            "grant_row.scope_organization_id, grant_row.scope_store_id, "
            "grant_row.scope_department_id FROM tenant_members AS member "
            "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
            "AND grant_row.member_id = member.id WHERE grant_row.tenant_id = %s "
            "AND grant_row.role_id = %s AND grant_row.status = 'active' "
            "AND grant_row.valid_from <= %s AND grant_row.valid_until > %s "
            "ORDER BY member.created_at, member.id",
            (tenant_id, role_id, now, now),
        )

    def insert_preview(
        self, preview_id: str, token_hash: bytes, actor_type: str, actor_account_id: str | None,
        actor_member_id: str | None, actor_session_id: str | None, tenant_id: str | None,
        role_id: str | None, surface: str, base_version: int, draft_digest: bytes,
        expires_at: datetime, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO access_role_revision_previews "
            "(id, token_hash, actor_type, actor_account_id, actor_member_id, actor_session_id, "
            "tenant_id, role_id, surface, base_version, draft_digest, status, expires_at, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)",
            (preview_id, token_hash, actor_type, actor_account_id, actor_member_id, actor_session_id,
             tenant_id, role_id, surface, base_version, draft_digest, expires_at, now),
        )

    def find_preview(self, token_hash: bytes, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, actor_type, actor_account_id, actor_member_id, actor_session_id, tenant_id, "
            "role_id, surface, base_version, draft_digest, status, expires_at FROM "
            "access_role_revision_previews WHERE token_hash = %s" + (" FOR UPDATE" if for_update else ""),
            (token_hash,),
        )

    def use_preview(self, preview_id: str, now: datetime) -> None:
        self._write(
            "UPDATE access_role_revision_previews SET status = 'used', used_at = %s "
            "WHERE id = %s AND status = 'pending'",
            (now, preview_id),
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