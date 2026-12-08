from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from app.models.governance import (
    EffectivePermissionCheck,
    EffectivePermissionCheckInput,
    GrantAppendRequest,
    GrantBundle,
    GrantReplaceRequest,
    GrantRevokeRequest,
)
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.effective_permissions import EffectivePermissionService
from app.services.member_grants import MemberGrantService


def get_grant_service(request: Request) -> MemberGrantService:
    service = request.app.state.member_grant_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "成员授权服务暂不可用")
    return service


def get_effective_service(request: Request) -> EffectivePermissionService:
    service = request.app.state.effective_permission_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "有效权限服务暂不可用")
    return service


Grants = Annotated[MemberGrantService, Depends(get_grant_service)]
Effective = Annotated[EffectivePermissionService, Depends(get_effective_service)]
tenant_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["成员定时授权"])
platform_router = APIRouter(
    prefix="/platform/tenants/{tenant_id}", route_class=AccessRoute, tags=["平台成员定时授权"],
)
access_router = APIRouter(prefix="/access", route_class=AccessRoute, tags=["有效权限"])


def _keys(request: Request) -> tuple[str | None, str | None]:
    return request.cookies.get(PLATFORM_COOKIE), request.cookies.get(TENANT_COOKIE)


@tenant_router.get("/members/{member_id}/grants", response_model=GrantBundle)
def tenant_grants(member_id: UUID, service: Grants, request: Request) -> GrantBundle:
    return service.list_grants(
        "", str(member_id), request.cookies.get(TENANT_COOKIE), platform=False,
    )


@tenant_router.post("/members/{member_id}/grants", response_model=GrantBundle)
def tenant_append_grant(
    member_id: UUID, data: GrantAppendRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.append(
        "", str(member_id), request.cookies.get(TENANT_COOKIE), platform=False,
        idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@tenant_router.put("/members/{member_id}/grants", response_model=GrantBundle)
def tenant_replace_grants(
    member_id: UUID, data: GrantReplaceRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.replace(
        "", str(member_id), request.cookies.get(TENANT_COOKIE), platform=False,
        idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@tenant_router.post("/members/{member_id}/grants/revoke-all", response_model=GrantBundle)
@tenant_router.delete("/members/{member_id}/grants", response_model=GrantBundle)
def tenant_revoke_all(
    member_id: UUID, data: GrantRevokeRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.revoke(
        "", str(member_id), request.cookies.get(TENANT_COOKIE), platform=False,
        grant_id=None, idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@tenant_router.post("/members/{member_id}/grants/{grant_id}/revoke", response_model=GrantBundle)
@tenant_router.delete("/members/{member_id}/grants/{grant_id}", response_model=GrantBundle)
def tenant_revoke_grant(
    member_id: UUID, grant_id: UUID, data: GrantRevokeRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.revoke(
        "", str(member_id), request.cookies.get(TENANT_COOKIE), platform=False,
        grant_id=str(grant_id), idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@tenant_router.post("/effective-permissions/check", response_model=EffectivePermissionCheck)
def tenant_effective(
    data: EffectivePermissionCheckInput, service: Effective, request: Request,
) -> EffectivePermissionCheck:
    return service.check("", request.cookies.get(TENANT_COOKIE), platform=False, data=data)


@platform_router.get("/members/{member_id}/grants", response_model=GrantBundle)
def platform_grants(
    tenant_id: UUID, member_id: UUID, service: Grants, request: Request,
) -> GrantBundle:
    return service.list_grants(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE), platform=True,
    )


@platform_router.post("/members/{member_id}/grants", response_model=GrantBundle)
def platform_append_grant(
    tenant_id: UUID, member_id: UUID, data: GrantAppendRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.append(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE), platform=True,
        idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@platform_router.put("/members/{member_id}/grants", response_model=GrantBundle)
def platform_replace_grants(
    tenant_id: UUID, member_id: UUID, data: GrantReplaceRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.replace(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE), platform=True,
        idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@platform_router.post("/members/{member_id}/grants/revoke-all", response_model=GrantBundle)
@platform_router.delete("/members/{member_id}/grants", response_model=GrantBundle)
def platform_revoke_all(
    tenant_id: UUID, member_id: UUID, data: GrantRevokeRequest, service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.revoke(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE), platform=True,
        grant_id=None, idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@platform_router.post("/members/{member_id}/grants/{grant_id}/revoke", response_model=GrantBundle)
@platform_router.delete("/members/{member_id}/grants/{grant_id}", response_model=GrantBundle)
def platform_revoke_grant(
    tenant_id: UUID, member_id: UUID, grant_id: UUID, data: GrantRevokeRequest,
    service: Grants, request: Request,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> GrantBundle:
    result, _ = service.revoke(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE), platform=True,
        grant_id=str(grant_id), idempotency_key=str(idempotency_key) if idempotency_key else None,
        request_id=request.state.request_id, data=data,
    )
    return result


@platform_router.post("/effective-permissions/check", response_model=EffectivePermissionCheck)
def platform_effective(
    tenant_id: UUID, data: EffectivePermissionCheckInput, service: Effective, request: Request,
) -> EffectivePermissionCheck:
    return service.check(
        str(tenant_id), request.cookies.get(PLATFORM_COOKIE), platform=True, data=data,
    )


@access_router.post("/effective-permissions/check", response_model=EffectivePermissionCheck)
def access_effective(
    data: EffectivePermissionCheckInput, service: Effective, request: Request,
) -> EffectivePermissionCheck:
    platform, tenant = _keys(request)
    tenant_id = str(data.tenant_id) if data.tenant_id else None
    if platform:
        if tenant_id is None:
            raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
        return service.check(tenant_id, platform, platform=True, data=data)
    if tenant_id is not None:
        raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
    return service.check("", tenant, platform=False, data=data)