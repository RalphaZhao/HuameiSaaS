from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response

from app.models.access import (
    InvitationActivateRequest,
    InvitationVerifyRequest,
    InvitationVerifyResponse,
    TenantAccessResponse,
    TenantLoginRequest,
    TenantSessionsResponse,
)
from app.models.auth import LogoutRequest, RevokeRequest
from app.routes.access_common import (
    AUTH_UNAVAILABLE_CODE, AUTH_UNAVAILABLE_MESSAGE, AccessRoute,
)
from app.services.access import AccessError, SESSION_LIFETIME
from app.services.tenant_auth import TenantAuthService


COOKIE = "huamei_tenant_session"
SessionToken = Annotated[str | None, Cookie(alias=COOKIE)]


class TenantAuthRoute(AccessRoute):
    auth_error_mapping = True


def get_service(request: Request) -> TenantAuthService:
    service = request.app.state.tenant_auth_service
    if service is None:
        raise AccessError(503, AUTH_UNAVAILABLE_CODE, AUTH_UNAVAILABLE_MESSAGE)
    return service


Service = Annotated[TenantAuthService, Depends(get_service)]
router = APIRouter(
    prefix="/tenant/auth", route_class=TenantAuthRoute, tags=["租户认证"],
)


@router.post("/login")
def login(
    data: TenantLoginRequest, request: Request, response: Response, service: Service,
) -> TenantAccessResponse:
    result, token, max_age = service.login(
        data, request.headers.get("user-agent"), request.state.request_id,
    )
    _set_cookie(request, response, token, max_age)
    return result


@router.get("/me")
def me(service: Service, token: SessionToken = None) -> TenantAccessResponse:
    return service.me(token)


@router.get("/sessions")
def sessions(service: Service, token: SessionToken = None) -> TenantSessionsResponse:
    return service.sessions(token)


@router.post("/sessions/{session_id}/revoke", status_code=204)
def revoke(
    session_id: UUID, data: RevokeRequest, request: Request, response: Response,
    service: Service,
    proof: Annotated[str | None, Header(alias="X-Reauth-Proof")] = None,
    token: SessionToken = None,
) -> Response:
    if service.revoke(
        token, str(session_id), data.reason, proof, request.state.request_id,
        request.method, request.url.path,
    ):
        _clear_cookie(request, response)
    response.status_code = 204
    return response


@router.post("/logout", status_code=204)
def logout(
    data: LogoutRequest, request: Request, response: Response,
    service: Service, token: SessionToken = None,
) -> Response:
    service.logout(token, request.state.request_id)
    _clear_cookie(request, response)
    response.status_code = 204
    return response


@router.post("/invitations/verify")
def verify_invitation(
    data: InvitationVerifyRequest, request: Request, service: Service,
) -> InvitationVerifyResponse:
    return service.verify_invitation(data, request.state.request_id)


@router.post("/invitations/activate")
def activate_invitation(
    data: InvitationActivateRequest, request: Request, response: Response, service: Service,
) -> TenantAccessResponse:
    result, token, max_age = service.activate(
        data, request.headers.get("user-agent"), request.state.request_id,
    )
    _set_cookie(request, response, token, max_age)
    return result


def _set_cookie(
    request: Request, response: Response, token: str, max_age: int,
) -> None:
    response.set_cookie(
        COOKIE, token, max_age=max_age,
        secure=request.app.state.settings.auth_cookie_secure, httponly=True, samesite="strict",
    )


def _clear_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE, secure=request.app.state.settings.auth_cookie_secure,
        httponly=True, samesite="strict",
    )
