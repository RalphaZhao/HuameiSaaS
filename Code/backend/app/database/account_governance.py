import json
from datetime import datetime
from typing import Any
from uuid import uuid4

from pymysql.connections import Connection


class AccountGovernanceRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def list_accounts(self, query: str, status: str | None, role_id: str | None) -> list[dict]:
        conditions = ["1 = 1"]
        parameters: list[Any] = []
        if query:
            conditions.append("(account.username LIKE %s OR account.display_name LIKE %s OR account.contact LIKE %s)")
            like = f"%{query}%"
            parameters.extend((like, like, like))
        if status:
            conditions.append("account.status = %s")
            parameters.append(status)
        if role_id:
            conditions.append(
                "EXISTS (SELECT 1 FROM platform_account_role_bindings AS filter_binding "
                "WHERE filter_binding.account_id = account.id AND filter_binding.role_id = %s "
                "AND filter_binding.status = 'active')"
            )
            parameters.append(role_id)
        return self._all(
            "SELECT account.id, account.username, account.display_name, account.contact, "
            "account.status, account.version, account.auth_epoch, account.created_at, "
            "(SELECT MAX(session.created_at) FROM platform_sessions AS session "
            " WHERE session.account_id = account.id) AS last_login_at, "
            "EXISTS (SELECT 1 FROM platform_account_role_bindings AS admin_binding "
            "JOIN platform_roles AS admin_role ON admin_role.id = admin_binding.role_id "
            "WHERE admin_binding.account_id = account.id AND admin_binding.status = 'active' "
            "AND admin_binding.tenant_id IS NULL AND admin_role.code = 'platform_admin' "
            "AND admin_role.status = 'active') AS last_admin "
            "FROM platform_accounts AS account WHERE " + " AND ".join(conditions) +
            " ORDER BY account.created_at, account.id",
            tuple(parameters),
        )

    def find_account(self, account_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT account.id, account.username, account.display_name, account.contact, account.status, "
            "account.version, account.auth_epoch, account.created_at, "
            "(SELECT MAX(session.created_at) FROM platform_sessions AS session "
            " WHERE session.account_id = account.id) AS last_login_at "
            "FROM platform_accounts AS account WHERE account.id = %s" + (" FOR UPDATE" if for_update else ""),
            (account_id,),
        )

    def find_account_by_username(self, username: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, username, display_name, contact, status, version, auth_epoch, created_at "
            "FROM platform_accounts WHERE username = %s" + (" FOR UPDATE" if for_update else ""),
            (username,),
        )

    def bindings(self, account_id: str, now: datetime) -> list[dict]:
        return self._all(
            "SELECT binding.id, binding.role_id, binding.tenant_id, binding.status, binding.scope_type, "
            "binding.scope_organization_id, binding.scope_store_id, binding.scope_department_id, "
            "binding.role_version, role.code, role.name, role.version AS current_role_version "
            "FROM platform_account_role_bindings AS binding "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "WHERE binding.account_id = %s AND binding.status = 'active' "
            "AND binding.valid_from <= %s AND (binding.valid_until IS NULL OR binding.valid_until > %s) "
            "ORDER BY binding.created_at, binding.id",
            (account_id, now, now),
        )

    def active_admins(self, now: datetime) -> list[str]:
        return [
            row["account_id"] for row in self._all(
                "SELECT DISTINCT account.id AS account_id "
                "FROM platform_accounts AS account "
                "JOIN platform_account_role_bindings AS binding ON binding.account_id = account.id "
                "JOIN platform_roles AS role ON role.id = binding.role_id "
                "WHERE account.status = 'active' AND binding.status = 'active' "
                "AND binding.tenant_id IS NULL AND binding.valid_from <= %s "
                "AND (binding.valid_until IS NULL OR binding.valid_until > %s) "
                "AND role.status = 'active' AND role.code = 'platform_admin'",
                (now, now),
            )
        ]

    def lock_admin_role(self) -> dict | None:
        return self._one(
            "SELECT id, code, name, description, version, status FROM platform_roles "
            "WHERE code = 'platform_admin' FOR UPDATE",
            (),
        )

    def roles(self, role_ids: list[str], *, active_only: bool = False) -> list[dict]:
        if not role_ids:
            return []
        placeholders = ", ".join(["%s"] * len(role_ids))
        sql = (
            "SELECT id, code, name, version, status, created_at FROM platform_roles "
            f"WHERE id IN ({placeholders})"
        )
        if active_only:
            sql += " AND status = 'active'"
        return self._all(sql, tuple(role_ids))

    def tenant_scope_valid(
        self, tenant_id: str | None, organization_id: str | None, store_id: str | None,
        department_id: str | None,
    ) -> bool:
        if tenant_id is None:
            return organization_id is None and store_id is None and department_id is None
        if organization_id is None:
            return store_id is None and department_id is None
        row = self._one(
            "SELECT organization.id, store_row.id AS store_id, department.id AS department_id "
            "FROM tenant_organizations AS organization "
            "LEFT JOIN tenant_stores AS store_row ON store_row.tenant_id = organization.tenant_id "
            "AND store_row.organization_id = organization.id AND store_row.id = %s "
            "LEFT JOIN tenant_departments AS department ON department.tenant_id = organization.tenant_id "
            "AND department.organization_id = organization.id AND department.id = %s "
            "WHERE organization.tenant_id = %s AND organization.id = %s "
            "AND (store_row.id IS NOT NULL OR %s IS NULL) "
            "AND (department.id IS NOT NULL OR %s IS NULL) "
            "AND (department.id IS NULL OR department.store_id = %s)",
            (store_id, department_id, tenant_id, organization_id, store_id, department_id, store_id),
        )
        return row is not None

    def tenant_scope_matches(
        self, tenant_id: str, organization_id: str | None, store_id: str | None,
        department_id: str | None,
    ) -> bool:
        return self.tenant_scope_valid(tenant_id, organization_id, store_id, department_id)

    def create_account(
        self, account_id: str, username: str, display_name: str, contact: str,
        password_hash: str, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO platform_accounts "
            "(id, username, display_name, contact, password_hash, status, created_at, version, auth_epoch) "
            "VALUES (%s, %s, %s, %s, %s, 'active', %s, 1, 1)",
            (account_id, username, display_name, contact, password_hash, now),
        )

    def update_profile(
        self, account_id: str, display_name: str, contact: str, now: datetime,
    ) -> None:
        self._write(
            "UPDATE platform_accounts SET display_name = %s, contact = %s, version = version + 1 "
            "WHERE id = %s",
            (display_name, contact, account_id),
        )

    def set_status(self, account_id: str, status: str, now: datetime) -> None:
        self._write(
            "UPDATE platform_accounts SET status = %s, version = version + 1, "
            "auth_epoch = auth_epoch + 1 WHERE id = %s",
            (status, account_id),
        )

    def revoke_sessions(self, account_id: str, now: datetime) -> None:
        self._write(
            "UPDATE platform_sessions SET revoked_at = %s "
            "WHERE account_id = %s AND revoked_at IS NULL",
            (now, account_id),
        )

    def replace_bindings(
        self, account_id: str, bindings: list[dict], actor_id: str, now: datetime,
    ) -> None:
        existing = self._all(
            "SELECT id, role_id, tenant_id, tenant_key, status "
            "FROM platform_account_role_bindings WHERE account_id = %s FOR UPDATE",
            (account_id,),
        )
        existing_by_scope = {
            (row["role_id"], row["tenant_key"]): row for row in existing
        }
        desired = {
            (binding["role_id"], binding["tenant_id"] or ""): binding
            for binding in bindings
        }
        for (role_id, tenant_key), row in existing_by_scope.items():
            if row["status"] == "active" and (role_id, tenant_key) not in desired:
                self._write(
                    "UPDATE platform_account_role_bindings SET status = 'revoked' WHERE id = %s",
                    (row["id"],),
                )
        for (role_id, tenant_key), binding in desired.items():
            row = existing_by_scope.get((role_id, tenant_key))
            if row:
                self._write(
                    "UPDATE platform_account_role_bindings SET status = 'active', role_version = %s, "
                    "scope_type = %s, scope_organization_id = %s, scope_store_id = %s, "
                    "scope_department_id = %s, valid_from = %s, valid_until = NULL, created_by = %s, "
                    "tenant_id = %s WHERE id = %s",
                    (binding["role_version"], binding["scope_type"], binding["organization_id"],
                     binding["store_id"], binding["department_id"], now, actor_id,
                     binding["tenant_id"], row["id"]),
                )
            else:
                self._write(
                    "INSERT INTO platform_account_role_bindings "
                    "(id, account_id, role_id, tenant_id, status, valid_from, created_by, created_at, "
                    "role_version, scope_type, scope_organization_id, scope_store_id, scope_department_id) "
                    "VALUES (%s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s)",
                    (str(uuid4()), account_id, role_id, binding["tenant_id"], now, actor_id, now,
                     binding["role_version"], binding["scope_type"], binding["organization_id"],
                     binding["store_id"], binding["department_id"]),
                )

    def bump_epoch(self, account_id: str, now: datetime) -> None:
        self._write(
            "UPDATE platform_accounts SET version = version + 1, auth_epoch = auth_epoch + 1 "
            "WHERE id = %s",
            (account_id,),
        )

    def tenant_exists(self, tenant_id: str) -> bool:
        return self._one("SELECT id FROM tenants WHERE id = %s", (tenant_id,)) is not None

    def actor_can_tenant(self, account_id: str, tenant_id: str, now: datetime) -> bool:
        row = self._one(
            "SELECT 1 AS allowed FROM platform_account_role_bindings AS binding "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
            "JOIN permission_actions AS action ON action.id = role_action.action_id "
            "WHERE binding.account_id = %s AND binding.status = 'active' "
            "AND binding.valid_from <= %s AND (binding.valid_until IS NULL OR binding.valid_until > %s) "
            "AND role.status = 'active' AND (binding.tenant_id = %s OR "
            "(binding.tenant_id IS NULL AND action.code = 'platform.tenant.read_all')) LIMIT 1",
            (account_id, now, now, tenant_id),
        )
        return row is not None

    def role_actions(self, role_ids: list[str]) -> dict[str, set[str]]:
        if not role_ids:
            return {}
        placeholders = ", ".join(["%s"] * len(role_ids))
        rows = self._all(
            "SELECT role.id AS role_id, action.code FROM platform_roles AS role "
            "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
            "JOIN permission_actions AS action ON action.id = role_action.action_id "
            f"WHERE role.id IN ({placeholders})",
            tuple(role_ids),
        )
        result = {role_id: set() for role_id in role_ids}
        for row in rows:
            result[row["role_id"]].add(row["code"])
        return result

    def begin_idempotency(
        self, record_id: str, account_id: str, key: str, operation: str,
        digest: bytes, now: datetime,
    ) -> dict:
        with self._connection.cursor() as cursor:
            inserted = cursor.execute(
                "INSERT INTO platform_idempotency_records "
                "(id, account_id, idempotency_key, operation, request_digest, status, created_at) "
                "VALUES (%s, %s, %s, %s, %s, 'processing', %s) "
                "ON DUPLICATE KEY UPDATE id = id",
                (record_id, account_id, key, operation, digest, now),
            )
        row = self._one(
            "SELECT id, operation, request_digest, status, response_status, response_body "
            "FROM platform_idempotency_records WHERE account_id = %s AND idempotency_key = %s FOR UPDATE",
            (account_id, key),
        )
        if row is None:
            raise RuntimeError("平台幂等记录写入失败")
        row["created"] = inserted == 1
        return row

    def complete_idempotency(
        self, record_id: str, response_status: int, body: dict, now: datetime,
    ) -> None:
        self._write(
            "UPDATE platform_idempotency_records SET status = 'completed', response_status = %s, "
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