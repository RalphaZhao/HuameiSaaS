import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.models.access import AccessPermissions, VisibleScope
from app.services.tenancy_rules import (
    TENANT_DEPARTMENT_MANAGE,
    TENANT_DEPARTMENT_READ,
    TENANT_MEMBER_CREATE,
    TENANT_MEMBER_INVITATION,
    TENANT_MEMBER_READ,
    TENANT_MEMBER_SCOPE,
    TENANT_MEMBER_STATUS,
    TENANT_MEMBER_UPDATE,
    TENANT_ORGANIZATION_CREATE,
    TENANT_ORGANIZATION_MANAGE,
    TENANT_ORGANIZATION_READ,
    TENANT_STORE_MANAGE,
    TENANT_STORE_READ,
)


IDLE_TIMEOUT = timedelta(minutes=30)
SESSION_LIFETIME = timedelta(hours=8)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LIMIT = 5
INVITATION_LIFETIME = timedelta(hours=72)
logger = logging.getLogger(__name__)


class AccessError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *,
        retry_after: int | None = None, details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.retry_after = retry_after
        self.details = details


@dataclass(frozen=True)
class ActorContext:
    actor_type: str
    tenant_id: str
    actor_id: str
    account_id: str | None
    member_id: str | None
    actions: frozenset[str]
    scopes: tuple[VisibleScope, ...]
    unrestricted: bool = False
    username: str = ""
    display_name: str = ""
    session_id: str | None = None


@dataclass(frozen=True)
class AccessContext:
    tenant_id: str
    tenant_code: str
    tenant_name: str
    tenant_status: str
    member_id: str
    username: str
    display_name: str
    actions: frozenset[str]
    scopes: tuple[VisibleScope, ...]
    session_id: str | None = None


def now_utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value is not None else None


def access_permissions(actions: set[str] | frozenset[str]) -> AccessPermissions:
    return AccessPermissions(
        actions=sorted(actions),
        can_read_organizations=TENANT_ORGANIZATION_READ in actions,
        can_manage_organizations=TENANT_ORGANIZATION_MANAGE in actions,
        can_create_organizations=TENANT_ORGANIZATION_CREATE in actions,
        can_read_stores=TENANT_STORE_READ in actions,
        can_manage_stores=TENANT_STORE_MANAGE in actions,
        can_read_departments=TENANT_DEPARTMENT_READ in actions,
        can_manage_departments=TENANT_DEPARTMENT_MANAGE in actions,
        can_read_members=TENANT_MEMBER_READ in actions,
        can_manage_members=bool(actions & {
            TENANT_MEMBER_CREATE, TENANT_MEMBER_UPDATE, TENANT_MEMBER_STATUS,
            TENANT_MEMBER_SCOPE, TENANT_MEMBER_INVITATION,
        }),
    )


def visible_scope_models(rows: list[dict]) -> list[VisibleScope]:
    return [
        VisibleScope(
            role_id=row.get("role_id"),
            role_name=row.get("role_name"),
            role_version=row.get("role_version"),
            status=row.get("status"),
            scope_type=row.get("scope_type", "organization"),
            organization_id=row["scope_organization_id"],
            store_id=row["scope_store_id"],
            department_id=row["scope_department_id"],
        )
        for row in rows
    ]


def require_action(context: AccessContext, action: str) -> None:
    if action not in context.actions:
        raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")


def scope_allows_organization(context: AccessContext | ActorContext, organization_id: str) -> bool:
    return getattr(context, "unrestricted", False) or any(
        scope.scope_type == "tenant" or str(scope.organization_id) == organization_id
        for scope in context.scopes
    )


def scope_allows_tenant_global(context: AccessContext | ActorContext) -> bool:
    return getattr(context, "unrestricted", False) or any(scope.scope_type == "tenant" for scope in context.scopes)


def scope_allows_organization_manage(context: AccessContext | ActorContext, organization_id: str) -> bool:
    return getattr(context, "unrestricted", False) or any(
        scope.scope_type == "tenant"
        or (
            str(scope.organization_id) == organization_id
            and scope.store_id is None and scope.department_id is None
        )
        for scope in context.scopes
    )


def scope_allows_store(context: AccessContext | ActorContext, organization_id: str, store_id: str) -> bool:
    return getattr(context, "unrestricted", False) or any(
        scope.scope_type == "tenant"
        or (
            str(scope.organization_id) == organization_id
            and (scope.store_id is None or str(scope.store_id) == store_id)
        )
        for scope in context.scopes
    )


def scope_allows_store_manage(context: AccessContext | ActorContext, organization_id: str, store_id: str) -> bool:
    return getattr(context, "unrestricted", False) or any(
        scope.scope_type == "tenant"
        or (
            str(scope.organization_id) == organization_id
            and scope.department_id is None
            and (scope.store_id is None or str(scope.store_id) == store_id)
        )
        for scope in context.scopes
    )


def scope_allows_department_manage(
    context: AccessContext | ActorContext, organization_id: str, store_id: str | None, department_id: str,
) -> bool:
    if not store_id:
        return scope_allows_organization_manage(context, organization_id)
    return getattr(context, "unrestricted", False) or any(
        scope.scope_type == "tenant"
        or (
            str(scope.organization_id) == organization_id
            and (
                (scope.store_id is None and scope.department_id is None)
                or (
                    scope.store_id is not None and str(scope.store_id) == store_id
                    and (scope.department_id is None or str(scope.department_id) == department_id)
                )
            )
        )
        for scope in context.scopes
    )


def scope_allows_department(
    context: AccessContext | ActorContext, organization_id: str, store_id: str | None, department_id: str,
) -> bool:
    return getattr(context, "unrestricted", False) or any(
        scope.scope_type == "tenant"
        or (
            str(scope.organization_id) == organization_id
            and (scope.store_id is None or (store_id is not None and str(scope.store_id) == store_id))
            and (scope.department_id is None or str(scope.department_id) == department_id)
        )
        for scope in context.scopes
    )


def record_failure(
    database: Database, *, request_id: str, action: str, target_type: str, target_id: str,
    outcome: str, reason: str, tenant_id: str | None = None,
    actor_member_id: str | None = None, actor_account_id: str | None = None,
) -> None:
    try:
        with database.transaction() as connection:
            TenantAuthRepository(connection).audit(
                request_id, "tenant" if actor_member_id else ("platform" if actor_account_id else "system"),
                actor_member_id, actor_account_id, tenant_id, action, target_type, target_id,
                outcome, now_utc(), reason=reason[:500],
            )
    except Exception as audit_error:
        logger.warning(
            "failure_audit_write_failed %s",
            json.dumps({
                "event": "failure_audit_write_failed",
                "requestId": request_id,
                "action": action,
                "targetType": target_type,
                "outcome": outcome,
                "reasonCode": reason.split(":", 1)[0][:64],
                "actorType": "tenant" if actor_member_id else ("platform" if actor_account_id else "system"),
                "tenantPresent": tenant_id is not None,
                "errorType": type(audit_error).__name__,
            }, ensure_ascii=False, separators=(",", ":")),
        )
        return


def audit_success(
    connection, *, request_id: str, action: str, target_type: str, target_id: str,
    tenant_id: str, now: datetime, actor_member_id: str | None = None,
    actor_account_id: str | None = None, reason: str | None = None,
    before: dict[str, Any] | None = None, after: dict[str, Any] | None = None,
) -> None:
    TenantAuthRepository(connection).audit(
        request_id, "tenant" if actor_member_id else "platform", actor_member_id, actor_account_id,
        tenant_id, action, target_type, target_id, "success", now, reason=reason,
        before=before, after=after,
    )
