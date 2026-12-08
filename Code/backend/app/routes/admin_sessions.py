from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from app.models.security import AdminSessionList, AdminSessionRevoke, RevokedCount
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.admin_sessions import AdminSessionService


def get_service(request: Request) -> AdminSessionService:
    service = request.app.state.admin_session_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "会话管理服务暂不可用")
    return service


Service = Annotated[AdminSessionService, Depends(get_service)]
platform_router = APIRouter(prefix="/platform", route_class=AccessRoute, tags=["管理员会话"])
tenant_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["租户会话管理"])
Proof = Annotated[str | None, Header(alias="X-Reauth-Proof")]


@platform_router.get("/accounts/{account_id}/sessions", response_model=AdminSessionList)
def platform_account_sessions(account_id: UUID, service: Service, request: Request) -> AdminSessionList:
    return service.platform_account_sessions(str(account_id), request.cookies.get(PLATFORM_COOKIE))


@platform_router.post("/accounts/{account_id}/sessions/{session_id}/revoke", response_model=RevokedCount)
def revoke_platform_session(
    account_id: UUID, session_id: UUID, data: AdminSessionRevoke, service: Service,
    request: Request, proof: Proof = None,
) -> RevokedCount:
    data = data.model_copy(update={"session_id": session_id})
    return service.revoke_platform_sessions(
        str(account_id), request.cookies.get(PLATFORM_COOKIE), data, proof,
        request.state.request_id, request.method, request.url.path,
    )


@platform_router.post("/accounts/{account_id}/sessions/revoke-all", response_model=RevokedCount)
def revoke_platform_sessions(
    account_id: UUID, data: AdminSessionRevoke, service: Service, request: Request,
    proof: Proof = None,
) -> RevokedCount:
    data = data.model_copy(update={"session_id": None})
    return service.revoke_platform_sessions(
        str(account_id), request.cookies.get(PLATFORM_COOKIE), data, proof,
        request.state.request_id, request.method, request.url.path,
    )


@platform_router.get("/tenants/{tenant_id}/members/{member_id}/sessions", response_model=AdminSessionList)
def platform_member_sessions(
    tenant_id: UUID, member_id: UUID, service: Service, request: Request,
) -> AdminSessionList:
    return service.platform_member_sessions(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE),
    )


@platform_router.post(
    "/tenants/{tenant_id}/members/{member_id}/sessions/{session_id}/revoke",
    response_model=RevokedCount,
)
def revoke_platform_member_session(
    tenant_id: UUID, member_id: UUID, session_id: UUID, data: AdminSessionRevoke,
    service: Service, request: Request, proof: Proof = None,
) -> RevokedCount:
    data = data.model_copy(update={"session_id": session_id})
    return service.revoke_platform_member_sessions(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE),
        data, proof, request.state.request_id, request.method, request.url.path,
    )


@platform_router.post(
    "/tenants/{tenant_id}/members/{member_id}/sessions/revoke-all",
    response_model=RevokedCount,
)
def revoke_platform_member_sessions(
    tenant_id: UUID, member_id: UUID, data: AdminSessionRevoke, service: Service,
    request: Request, proof: Proof = None,
) -> RevokedCount:
    data = data.model_copy(update={"session_id": None})
    return service.revoke_platform_member_sessions(
        str(tenant_id), str(member_id), request.cookies.get(PLATFORM_COOKIE),
        data, proof, request.state.request_id, request.method, request.url.path,
    )


@tenant_router.get("/members/{member_id}/sessions", response_model=AdminSessionList)
def tenant_member_sessions(member_id: UUID, service: Service, request: Request) -> AdminSessionList:
    return service.tenant_member_sessions(str(member_id), request.cookies.get(TENANT_COOKIE))


@tenant_router.post("/members/{member_id}/sessions/{session_id}/revoke", response_model=RevokedCount)
def revoke_tenant_member_session(
    member_id: UUID, session_id: UUID, data: AdminSessionRevoke, service: Service,
    request: Request, proof: Proof = None,
) -> RevokedCount:
    data = data.model_copy(update={"session_id": session_id})
    return service.revoke_tenant_member_sessions(
        str(member_id), request.cookies.get(TENANT_COOKIE), data, proof,
        request.state.request_id, request.method, request.url.path,
    )


@tenant_router.post("/members/{member_id}/sessions/revoke-all", response_model=RevokedCount)
def revoke_tenant_member_sessions(
    member_id: UUID, data: AdminSessionRevoke, service: Service, request: Request,
    proof: Proof = None,
) -> RevokedCount:
    data = data.model_copy(update={"session_id": None})
    return service.revoke_tenant_member_sessions(
        str(member_id), request.cookies.get(TENANT_COOKIE), data, proof,
        request.state.request_id, request.method, request.url.path,
    )
