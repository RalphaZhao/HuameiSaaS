import json
from datetime import datetime
from typing import Any

from app.database import Database
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.security import (
    AuditEventDetail, AuditEventList, AuditEventSummary, AuditPermissions,
)
from app.services.access import (
    AccessError, now_utc, scope_allows_tenant_global, utc,
)
from app.services.actors import resolve_platform_actor
from app.services.auth import AuthService
from app.services.tenant_auth import TenantAuthService


PLATFORM_READ = "platform.audit.read"
TENANT_READ = "tenant.audit.read"
PLATFORM_EXPORT = "platform.audit.export"
TENANT_EXPORT = "tenant.audit.export"


class AuditService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def platform_events(
        self, token: str | None, *, tenant_id: str | None, action: str | None,
        outcome: str | None, actor: str | None, target: str | None,
        snapshot_status: str | None, role_version: int | None, policy_version: int | None,
        start_at: datetime | None, end_at: datetime | None, page: int, page_size: int,
    ) -> AuditEventList:
        with self._database.transaction() as connection:
            can_export = False
            if tenant_id:
                platform_actor = resolve_platform_actor(connection, token, tenant_id)
                if (
                    TENANT_READ not in platform_actor.actions
                    or not scope_allows_tenant_global(platform_actor)
                ):
                    raise _not_found()
                tenant_ids = {tenant_id}
                can_export = TENANT_EXPORT in platform_actor.actions
            else:
                account, _, now = AuthService.require_session(AuthRepository(connection), token)
                permissions = PermissionRepository(connection)
                global_actions = permissions.global_actions(account["id"], now)
                if PLATFORM_READ in global_actions:
                    tenant_ids = None
                    can_export = PLATFORM_EXPORT in global_actions
                else:
                    _, candidates = permissions.authorized_tenant_ids(account["id"], now)
                    tenant_ids = {
                        item for item in candidates
                        if TENANT_READ in permissions.tenant_actions(account["id"], item, now)
                        and any(
                            row["scope_type"] == "tenant"
                            for row in permissions.tenant_scopes(account["id"], item, now)
                        )
                    }
                    can_export = any(
                        TENANT_EXPORT in permissions.tenant_actions(account["id"], item, now)
                        for item in tenant_ids
                    )
                    if not tenant_ids:
                        raise _not_found()
            return self._list(
                connection, tenant_ids, action, outcome, actor, target,
                snapshot_status, role_version, policy_version, start_at, end_at, page, page_size,
                AuditPermissions(can_read=True, can_export=can_export),
            )

    def tenant_events(
        self, token: str | None, *, action: str | None, outcome: str | None,
        actor: str | None, target: str | None, snapshot_status: str | None,
        role_version: int | None, policy_version: int | None,
        start_at: datetime | None, end_at: datetime | None, page: int, page_size: int,
    ) -> AuditEventList:
        with self._database.transaction() as connection:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
            if TENANT_READ not in context.actions or not scope_allows_tenant_global(context):
                raise _not_found()
            return self._list(
                connection, {context.tenant_id}, action, outcome, actor, target,
                snapshot_status, role_version, policy_version, start_at, end_at, page, page_size,
                AuditPermissions(
                    can_read=True,
                    can_export=TENANT_EXPORT in context.actions,
                ),
            )

    def platform_detail(self, event_id: int, token: str | None, tenant_id: str | None) -> AuditEventDetail:
        with self._database.transaction() as connection:
            if tenant_id:
                platform_actor = resolve_platform_actor(connection, token, tenant_id)
                if (
                    TENANT_READ not in platform_actor.actions
                    or not scope_allows_tenant_global(platform_actor)
                ):
                    raise _not_found()
                tenant_ids = {tenant_id}
            else:
                account, _, now = AuthService.require_session(AuthRepository(connection), token)
                permissions = PermissionRepository(connection)
                if PLATFORM_READ in permissions.global_actions(account["id"], now):
                    tenant_ids = None
                else:
                    _, candidates = permissions.authorized_tenant_ids(account["id"], now)
                    tenant_ids = {
                        item for item in candidates
                        if TENANT_READ in permissions.tenant_actions(account["id"], item, now)
                        and any(
                            row["scope_type"] == "tenant"
                            for row in permissions.tenant_scopes(account["id"], item, now)
                        )
                    }
            return self._detail(connection, event_id, tenant_ids)

    def tenant_detail(self, event_id: int, token: str | None) -> AuditEventDetail:
        with self._database.transaction() as connection:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
            if TENANT_READ not in context.actions or not scope_allows_tenant_global(context):
                raise _not_found()
            return self._detail(connection, event_id, {context.tenant_id})

    def _list(
        self, connection, tenant_ids: set[str] | None, action: str | None, outcome: str | None,
        actor: str | None, target: str | None, snapshot_status: str | None,
        role_version: int | None, policy_version: int | None,
        start_at: datetime | None, end_at: datetime | None, page: int, page_size: int,
        permissions: AuditPermissions,
    ) -> AuditEventList:
        conditions, parameters = self._conditions(
            tenant_ids, action, outcome, actor, target, snapshot_status,
            role_version, policy_version, start_at, end_at,
        )
        where = " WHERE " + " AND ".join(conditions)
        total = self._one(
            connection, "SELECT COUNT(*) AS total FROM audit_events" + where, tuple(parameters),
        )["total"]
        rows = self._all(
            connection,
            "SELECT id, request_id, actor_type, actor_account_id, actor_member_id, tenant_id, "
            "action, target_type, target_id, outcome, reason, snapshot_status, policy_version, "
            "happened_at FROM audit_events" + where +
            " ORDER BY happened_at DESC, id DESC LIMIT %s OFFSET %s",
            tuple(parameters + [page_size, (page - 1) * page_size]),
        )
        return AuditEventList(
            items=[_summary(row) for row in rows],
            total=int(total), page=page, page_size=page_size, permissions=permissions,
        )

    def _detail(self, connection, event_id: int, tenant_ids: set[str] | None) -> AuditEventDetail:
        conditions = ["id = %s"]
        parameters: list[Any] = [event_id]
        if tenant_ids is not None:
            if not tenant_ids:
                raise _not_found()
            conditions.append("tenant_id IN (" + ", ".join(["%s"] * len(tenant_ids)) + ")")
            parameters.extend(sorted(tenant_ids))
        row = self._one(
            connection,
            "SELECT id, request_id, actor_type, actor_account_id, actor_member_id, tenant_id, "
            "action, target_type, target_id, outcome, reason, before_data, after_data, "
            "snapshot_status, role_versions, authorization_snapshot, policy_version, happened_at "
            "FROM audit_events WHERE " + " AND ".join(conditions),
            tuple(parameters),
        )
        if row is None:
            raise _not_found()
        before = _json(row["before_data"])
        after = _json(row["after_data"])
        snapshot_status = row["snapshot_status"]
        if before is None and after is None:
            snapshot_status = "missing"
        elif before is None or after is None:
            snapshot_status = "partial"
        else:
            snapshot_status = "complete"
        role_versions = _json(row["role_versions"]) or []
        authorization = _json(row["authorization_snapshot"])
        summary = _summary({**row, "snapshot_status": snapshot_status})
        return AuditEventDetail(
            **summary.model_dump(mode="python"), before_values=before, after_values=after,
            full_snapshot={
                "beforeValues": before, "afterValues": after,
                "roleVersions": role_versions, "authorizationSnapshot": authorization,
                "policyVersion": row["policy_version"], "snapshotStatus": snapshot_status,
            },
            role_versions=role_versions, authorization_snapshot=authorization,
        )

    @staticmethod
    def _conditions(
        tenant_ids: set[str] | None, action: str | None, outcome: str | None,
        actor: str | None, target: str | None, snapshot_status: str | None,
        role_version: int | None, policy_version: int | None,
        start_at: datetime | None, end_at: datetime | None,
    ) -> tuple[list[str], list[Any]]:
        conditions: list[str] = ["1 = 1"]
        parameters: list[Any] = []
        if tenant_ids is not None:
            if not tenant_ids:
                conditions.append("1 = 0")
            else:
                conditions.append("tenant_id IN (" + ", ".join(["%s"] * len(tenant_ids)) + ")")
                parameters.extend(sorted(tenant_ids))
        if action:
            conditions.append("action = %s")
            parameters.append(action)
        if outcome:
            conditions.append("outcome = %s")
            parameters.append(outcome)
        if actor:
            conditions.append("(actor_account_id = %s OR actor_member_id = %s)")
            parameters.extend((actor, actor))
        if target:
            conditions.append("target_id = %s")
            parameters.append(target)
        if snapshot_status:
            conditions.append("snapshot_status = %s")
            parameters.append(snapshot_status)
        if role_version is not None:
            conditions.append("role_versions IS NOT NULL AND JSON_OVERLAPS(role_versions, JSON_ARRAY(%s))")
            parameters.append(role_version)
        if policy_version is not None:
            conditions.append("policy_version = %s")
            parameters.append(policy_version)
        if start_at is not None:
            conditions.append("happened_at >= %s")
            parameters.append(start_at)
        if end_at is not None:
            conditions.append("happened_at <= %s")
            parameters.append(end_at)
        return conditions, parameters

    @staticmethod
    def _one(connection, sql: str, parameters: tuple) -> dict:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    @staticmethod
    def _all(connection, sql: str, parameters: tuple) -> list[dict]:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())


def _summary(row: dict) -> AuditEventSummary:
    return AuditEventSummary(
        id=str(row["id"]), request_id=row["request_id"], actor_type=row["actor_type"],
        actor_account_id=row["actor_account_id"], actor_member_id=row["actor_member_id"],
        tenant_id=row["tenant_id"], action=row["action"], target_type=row["target_type"],
        target_id=row["target_id"], outcome=row["outcome"], reason=row["reason"],
        snapshot_status=row["snapshot_status"], policy_version=row["policy_version"],
        happened_at=utc(row["happened_at"]),
    )


def _json(value):
    if isinstance(value, str):
        return json.loads(value)
    return value


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
