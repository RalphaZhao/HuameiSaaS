from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.models.security import AuditEventDetail, AuditEventList
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.audit import AuditService


def get_service(request: Request) -> AuditService:
    service = request.app.state.audit_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "审计服务暂不可用")
    return service


Service = Annotated[AuditService, Depends(get_service)]
platform_router = APIRouter(prefix="/platform", route_class=AccessRoute, tags=["平台审计"])
tenant_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["租户审计"])


@platform_router.get("/audit-events", response_model=AuditEventList)
def platform_events(
    service: Service, request: Request,
    action: str | None = None, outcome: str | None = None, actor: str | None = None,
    target: str | None = None,
    snapshot_status: Annotated[str | None, Query(alias="snapshotStatus")] = None,
    role_version: Annotated[int | None, Query(alias="roleVersion", ge=0)] = None,
    policy_version: Annotated[int | None, Query(alias="policyVersion", ge=0)] = None,
    start_at: Annotated[datetime | None, Query(alias="startAt")] = None,
    end_at: Annotated[datetime | None, Query(alias="endAt")] = None,
    from_at: Annotated[datetime | None, Query(alias="from")] = None,
    to_at: Annotated[datetime | None, Query(alias="to")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> AuditEventList:
    return service.platform_events(
        request.cookies.get(PLATFORM_COOKIE), tenant_id=None, action=action,
        outcome=outcome, actor=actor, target=target, snapshot_status=snapshot_status,
        role_version=role_version, policy_version=policy_version,
        start_at=from_at or start_at, end_at=to_at or end_at,
        page=page, page_size=page_size,
    )


@platform_router.get("/tenants/{tenant_id}/audit-events", response_model=AuditEventList)
def platform_tenant_events(
    tenant_id: UUID, service: Service, request: Request,
    action: str | None = None, outcome: str | None = None, actor: str | None = None,
    target: str | None = None,
    snapshot_status: Annotated[str | None, Query(alias="snapshotStatus")] = None,
    role_version: Annotated[int | None, Query(alias="roleVersion", ge=0)] = None,
    policy_version: Annotated[int | None, Query(alias="policyVersion", ge=0)] = None,
    start_at: Annotated[datetime | None, Query(alias="startAt")] = None,
    end_at: Annotated[datetime | None, Query(alias="endAt")] = None,
    from_at: Annotated[datetime | None, Query(alias="from")] = None,
    to_at: Annotated[datetime | None, Query(alias="to")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> AuditEventList:
    return service.platform_events(
        request.cookies.get(PLATFORM_COOKIE), tenant_id=str(tenant_id), action=action,
        outcome=outcome, actor=actor, target=target, snapshot_status=snapshot_status,
        role_version=role_version, policy_version=policy_version,
        start_at=from_at or start_at, end_at=to_at or end_at,
        page=page, page_size=page_size,
    )


@platform_router.get("/audit-events/{event_id}", response_model=AuditEventDetail)
def platform_event_detail(event_id: int, service: Service, request: Request) -> AuditEventDetail:
    return service.platform_detail(event_id, request.cookies.get(PLATFORM_COOKIE), None)


@platform_router.get(
    "/tenants/{tenant_id}/audit-events/{event_id}", response_model=AuditEventDetail,
)
def platform_tenant_event_detail(
    tenant_id: UUID, event_id: int, service: Service, request: Request,
) -> AuditEventDetail:
    return service.platform_detail(event_id, request.cookies.get(PLATFORM_COOKIE), str(tenant_id))


@tenant_router.get("/audit-events", response_model=AuditEventList)
def tenant_events(
    service: Service, request: Request,
    action: str | None = None, outcome: str | None = None, actor: str | None = None,
    target: str | None = None,
    snapshot_status: Annotated[str | None, Query(alias="snapshotStatus")] = None,
    role_version: Annotated[int | None, Query(alias="roleVersion", ge=0)] = None,
    policy_version: Annotated[int | None, Query(alias="policyVersion", ge=0)] = None,
    start_at: Annotated[datetime | None, Query(alias="startAt")] = None,
    end_at: Annotated[datetime | None, Query(alias="endAt")] = None,
    from_at: Annotated[datetime | None, Query(alias="from")] = None,
    to_at: Annotated[datetime | None, Query(alias="to")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> AuditEventList:
    return service.tenant_events(
        request.cookies.get(TENANT_COOKIE), action=action, outcome=outcome,
        actor=actor, target=target, snapshot_status=snapshot_status,
        role_version=role_version, policy_version=policy_version,
        start_at=from_at or start_at, end_at=to_at or end_at,
        page=page, page_size=page_size,
    )


@tenant_router.get("/audit-events/{event_id}", response_model=AuditEventDetail)
def tenant_event_detail(event_id: int, service: Service, request: Request) -> AuditEventDetail:
    return service.tenant_detail(event_id, request.cookies.get(TENANT_COOKIE))
