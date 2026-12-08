from collections.abc import Callable
from typing import Annotated
from uuid import UUID, uuid4

import pymysql
from fastapi import APIRouter, Cookie, Depends, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.config import Settings
from app.models.auth import AccountResponse, LoginRequest, LogoutRequest, RevokeRequest, SessionsResponse
from app.routes.access_common import AUTH_UNAVAILABLE_CODE, AUTH_UNAVAILABLE_MESSAGE
from app.services.access import AccessError
from app.services.auth import AuthError, AuthService


COOKIE = "huamei_session"
SessionToken = Annotated[str | None, Cookie(alias=COOKIE)]


class AuthRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            request_id = _request_id(request)
            try:
                if request.method == "POST":
                    settings: Settings = request.app.state.settings
                    if request.headers.get("origin") not in settings.allowed_auth_origins:
                        raise AuthError(403, "FORBIDDEN_ORIGIN", "请求来源未获授权")
                    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type != "application/json":
                        raise AuthError(415, "UNSUPPORTED_MEDIA_TYPE", "请求必须使用 JSON 格式")
                response = await handle(request)
            except RequestValidationError:
                response = _error_response(
                    AuthError(422, "VALIDATION_ERROR", "请检查输入格式"), request_id,
                )
            except (AuthError, AccessError) as error:
                response = _error_response(error, request_id)
            except pymysql.MySQLError:
                response = _error_response(
                    AuthError(503, AUTH_UNAVAILABLE_CODE, AUTH_UNAVAILABLE_MESSAGE), request_id,
                )
            response.headers["X-Request-ID"] = request_id
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

        return guarded


def _error_response(error, request_id: str) -> JSONResponse:
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after is not None else None
    body = {"code": error.code, "message": str(error), "requestId": request_id}
    details = getattr(error, "details", None)
    if details is not None:
        body["details"] = details
    return JSONResponse(body, status_code=error.status, headers=headers)


def _request_id(request: Request) -> str:
    candidate = request.headers.get("x-request-id")
    request_id = str(uuid4())
    if candidate:
        try:
            request_id = str(UUID(candidate))
        except ValueError:
            pass
    request.state.request_id = request_id
    return request_id


def get_service(request: Request) -> AuthService:
    service = request.app.state.auth_service
    if service is None:
        raise AuthError(503, AUTH_UNAVAILABLE_CODE, AUTH_UNAVAILABLE_MESSAGE)
    return service


Service = Annotated[AuthService, Depends(get_service)]
router = APIRouter(prefix="/auth", route_class=AuthRoute, tags=["平台认证"])


@router.post("/platform/login")
def login(data: LoginRequest, request: Request, response: Response, auth: Service) -> AccountResponse:
    account, token, max_age = auth.login(data, request.headers.get("user-agent"))
    response.set_cookie(
        COOKIE, token, max_age=max_age,
        secure=request.app.state.settings.auth_cookie_secure, httponly=True, samesite="strict",
    )
    return AccountResponse(account=account)


@router.get("/me")
def me(auth: Service, token: SessionToken = None) -> AccountResponse:
    return AccountResponse(account=auth.me(token))


@router.get("/sessions")
def sessions(auth: Service, token: SessionToken = None) -> SessionsResponse:
    return SessionsResponse(items=auth.sessions(token))


@router.post("/sessions/{session_id}/revoke", status_code=204)
def revoke(
    session_id: UUID, data: RevokeRequest, request: Request, auth: Service,
    proof: Annotated[str | None, Header(alias="X-Reauth-Proof")] = None,
    token: SessionToken = None,
) -> Response:
    response = Response(status_code=204)
    if auth.revoke(
        token, str(session_id), data.reason, proof, request.state.request_id,
        request.method, request.url.path,
    ):
        _clear_cookie(request, response)
    return response


@router.post("/logout", status_code=204)
def logout(data: LogoutRequest, request: Request, auth: Service, token: SessionToken = None) -> Response:
    auth.logout(token)
    response = Response(status_code=204)
    _clear_cookie(request, response)
    return response


def _clear_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE, secure=request.app.state.settings.auth_cookie_secure,
        httponly=True, samesite="strict",
    )
