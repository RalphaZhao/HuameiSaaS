from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.models.governance import (
    ActionList,
    Role,
    RoleList,
    RoleMemberList,
    RolePreview,
    RolePreviewRequest,
    RoleStatusChange,
    RoleVersionList,
    RoleWriteInput,
)
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.access_governance import AccessGovernanceService


def get_service(request: Request) -> AccessGovernanceService:
    service = request.app.state.access_governance_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "角色治理服务暂不可用")
    return service


Service = Annotated[AccessGovernanceService, Depends(get_service)]
access_router = APIRouter(prefix="/access", route_class=AccessRoute, tags=["角色与授权"])
platform_router = APIRouter(prefix="/platform", route_class=AccessRoute, tags=["角色与授权别名"])
tenant_role_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["租户角色与动作"])


def _platform_tokens(request: Request) -> tuple[str | None, None]:
    return request.cookies.get(PLATFORM_COOKIE), None


def _tenant_tokens(request: Request) -> tuple[None, str | None]:
    return None, request.cookies.get(TENANT_COOKIE)


def _action_surface(value: str) -> str:
    normalized = {"tenantTemplate": "tenant", "tenantCustom": "tenant"}.get(value, value)
    if normalized not in {"platform", "tenant"}:
        raise AccessError(422, "VALIDATION_ERROR", "surface 必须为 platform 或 tenant")
    return normalized


def _role_surface(value: str) -> str:
    normalized = {"tenantTemplate": "tenant_template", "tenantCustom": "tenant_custom"}.get(value, value)
    if normalized not in {"platform", "tenant_template", "tenant_custom"}:
        raise AccessError(422, "VALIDATION_ERROR", "surface 无效")
    return normalized


def _tenant_role_surface(value: str) -> str:
    normalized = {"tenantTemplate": "tenant_template", "tenantCustom": "tenant_custom"}.get(value, value)
    if normalized not in {"tenant_template", "tenant_custom"}:
        raise AccessError(422, "VALIDATION_ERROR", "surface 必须为 tenant_template 或 tenant_custom")
    return normalized


@tenant_role_router.get("/actions", response_model=ActionList)
def tenant_actions(service: Service, request: Request) -> ActionList:
    return service.actions("tenant", None, request.cookies.get(TENANT_COOKIE))


@tenant_role_router.get("/roles", response_model=RoleList)
def tenant_roles(
    service: Service, request: Request,
    surface: str | None = None,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> RoleList:
    selected_surface = _tenant_role_surface(surface) if surface is not None else "tenant"
    return service.list_roles(
        selected_surface, None, request.cookies.get(TENANT_COOKIE), query=q, status=status,
        tenant_id=None, page=page, page_size=page_size,
    )


@tenant_role_router.post("/roles", response_model=Role, status_code=201)
def tenant_create_role(data: RoleWriteInput, service: Service, request: Request) -> Role:
    return service.save(
        None, None, request.cookies.get(TENANT_COOKIE), request.state.request_id, data,
    )


@tenant_role_router.post("/roles/revision-preview", response_model=RolePreview)
@tenant_role_router.post("/roles/new/preview", response_model=RolePreview, include_in_schema=False)
def tenant_revision_preview(
    data: RolePreviewRequest, service: Service, request: Request,
) -> RolePreview:
    role_id = str(data.role_id) if data.role_id else None
    return service.preview(
        role_id, None, request.cookies.get(TENANT_COOKIE), request.state.request_id, data,
    )


@tenant_role_router.get("/roles/options", response_model=RoleList)
def tenant_role_options(
    service: Service, request: Request,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=500)] = 500,
) -> RoleList:
    return service.list_roles(
        "tenant", None, request.cookies.get(TENANT_COOKIE), query="", status="active",
        tenant_id=None, page=page, page_size=page_size,
    )


@tenant_role_router.get("/roles/{role_id}", response_model=Role)
def tenant_role_detail(role_id: UUID, service: Service, request: Request) -> Role:
    return service.detail(
        role_id=str(role_id), platform_token=None,
        tenant_token=request.cookies.get(TENANT_COOKIE),
    )


@tenant_role_router.put("/roles/{role_id}", response_model=Role)
@tenant_role_router.patch("/roles/{role_id}", response_model=Role, include_in_schema=False)
def tenant_update_role(
    role_id: UUID, data: RoleWriteInput, service: Service, request: Request,
) -> Role:
    return service.save(
        str(role_id), None, request.cookies.get(TENANT_COOKIE), request.state.request_id, data,
    )


@tenant_role_router.post("/roles/{role_id}/preview", response_model=RolePreview)
def tenant_role_preview(
    role_id: UUID, data: RolePreviewRequest, service: Service, request: Request,
) -> RolePreview:
    return service.preview(
        str(role_id), None, request.cookies.get(TENANT_COOKIE), request.state.request_id, data,
    )


@tenant_role_router.post("/roles/{role_id}/status", response_model=Role)
def tenant_role_status(
    role_id: UUID, data: RoleStatusChange, service: Service, request: Request,
) -> Role:
    return service.change_status(
        str(role_id), None, request.cookies.get(TENANT_COOKIE), request.state.request_id, data,
    )


@tenant_role_router.get("/roles/{role_id}/members", response_model=RoleMemberList)
def tenant_role_members(role_id: UUID, service: Service, request: Request) -> RoleMemberList:
    return service.members(str(role_id), None, request.cookies.get(TENANT_COOKIE))


@tenant_role_router.get("/roles/{role_id}/versions", response_model=RoleVersionList)
def tenant_role_versions(role_id: UUID, service: Service, request: Request) -> RoleVersionList:
    return service.versions(str(role_id), None, request.cookies.get(TENANT_COOKIE))


@access_router.get("/actions", response_model=ActionList)
def actions(
    service: Service, request: Request,
    surface: Annotated[str, Query()] = "platform",
) -> ActionList:
    platform, tenant = _platform_tokens(request)
    return service.actions(_action_surface(surface), platform, tenant)


@platform_router.get("/actions", response_model=ActionList, include_in_schema=False)
def platform_actions(
    service: Service, request: Request,
    surface: Annotated[str, Query()] = "platform",
) -> ActionList:
    platform, tenant = _platform_tokens(request)
    return service.actions(_action_surface(surface), platform, tenant)


@access_router.get("/roles", response_model=RoleList)
def roles(
    service: Service, request: Request,
    surface: Annotated[str, Query()] = "platform",
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    tenant_id: Annotated[str | None, Query(alias="tenantId")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> RoleList:
    platform, tenant = _platform_tokens(request)
    return service.list_roles(
        _role_surface(surface), platform, tenant, query=q, status=status,
        tenant_id=tenant_id, page=page, page_size=page_size,
    )


@platform_router.get("/roles", response_model=RoleList, include_in_schema=False)
def platform_roles(
    service: Service, request: Request,
    surface: Annotated[str, Query()] = "platform",
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    tenant_id: Annotated[str | None, Query(alias="tenantId")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> RoleList:
    platform, tenant = _platform_tokens(request)
    return service.list_roles(
        _role_surface(surface), platform, tenant, query=q, status=status,
        tenant_id=tenant_id, page=page, page_size=page_size,
    )


@access_router.post("/roles", response_model=Role, status_code=201)
@platform_router.post("/roles", response_model=Role, status_code=201, include_in_schema=False)
def create_role(data: RoleWriteInput, service: Service, request: Request) -> Role:
    platform, tenant = _platform_tokens(request)
    return service.save(None, platform, tenant, request.state.request_id, data)


@access_router.post("/roles/revision-preview", response_model=RolePreview)
@platform_router.post("/roles/new/preview", response_model=RolePreview, include_in_schema=False)
def revision_preview(
    data: RolePreviewRequest, service: Service, request: Request,
) -> RolePreview:
    platform, tenant = _platform_tokens(request)
    role_id = str(data.role_id) if data.role_id else None
    return service.preview(role_id, platform, tenant, request.state.request_id, data)


@access_router.get("/roles/{role_id}", response_model=Role)
def role_detail(role_id: UUID, service: Service, request: Request) -> Role:
    platform, tenant = _platform_tokens(request)
    return service.detail(str(role_id), platform, tenant)


@platform_router.get("/roles/{role_id}", response_model=Role, include_in_schema=False)
def platform_role_detail(role_id: UUID, service: Service, request: Request) -> Role:
    platform, tenant = _platform_tokens(request)
    return service.detail(str(role_id), platform, tenant)


@access_router.put("/roles/{role_id}", response_model=Role)
def update_role(role_id: UUID, data: RoleWriteInput, service: Service, request: Request) -> Role:
    platform, tenant = _platform_tokens(request)
    return service.save(str(role_id), platform, tenant, request.state.request_id, data)


@platform_router.patch("/roles/{role_id}", response_model=Role, include_in_schema=False)
def platform_update_role(role_id: UUID, data: RoleWriteInput, service: Service, request: Request) -> Role:
    platform, tenant = _platform_tokens(request)
    return service.save(str(role_id), platform, tenant, request.state.request_id, data)


@platform_router.post("/roles/{role_id}/preview", response_model=RolePreview, include_in_schema=False)
def platform_role_preview(
    role_id: UUID, data: RolePreviewRequest, service: Service, request: Request,
) -> RolePreview:
    platform, tenant = _platform_tokens(request)
    return service.preview(str(role_id), platform, tenant, request.state.request_id, data)


@access_router.post("/roles/{role_id}/status", response_model=Role)
@platform_router.post("/roles/{role_id}/status", response_model=Role, include_in_schema=False)
def role_status(
    role_id: UUID, data: RoleStatusChange, service: Service, request: Request,
) -> Role:
    platform, tenant = _platform_tokens(request)
    return service.change_status(str(role_id), platform, tenant, request.state.request_id, data)


@access_router.get("/roles/{role_id}/members", response_model=RoleMemberList)
@platform_router.get("/roles/{role_id}/members", response_model=RoleMemberList, include_in_schema=False)
def role_members(role_id: UUID, service: Service, request: Request) -> RoleMemberList:
    platform, tenant = _platform_tokens(request)
    return service.members(str(role_id), platform, tenant)


@access_router.get("/roles/{role_id}/versions", response_model=RoleVersionList)
@platform_router.get("/roles/{role_id}/versions", response_model=RoleVersionList, include_in_schema=False)
def role_versions(role_id: UUID, service: Service, request: Request) -> RoleVersionList:
    platform, tenant = _platform_tokens(request)
    return service.versions(str(role_id), platform, tenant)