from collections.abc import Callable
from uuid import UUID, uuid4

import pymysql
from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.config import Settings
from app.services.access import AccessError
from app.services.auth import AuthError
from app.services.tenants import TenantError


WRITE_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})
AUTH_UNAVAILABLE_CODE = "AUTH_UNAVAILABLE"
AUTH_UNAVAILABLE_MESSAGE = "认证服务未连接数据库，请设置 HUAMEI_MYSQL_URL 并重启后端"


class AccessRoute(APIRoute):
    auth_error_mapping = False

    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            request_id = request_id_for(request)
            try:
                if request.method in WRITE_METHODS:
                    settings: Settings = request.app.state.settings
                    if request.headers.get("origin") not in settings.allowed_auth_origins:
                        raise AccessError(403, "FORBIDDEN_ORIGIN", "请求来源未获授权")
                    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type != "application/json":
                        raise AccessError(415, "UNSUPPORTED_MEDIA_TYPE", "请求必须使用 JSON 格式")
                response = await handle(request)
            except RequestValidationError:
                response = error_response(AccessError(422, "VALIDATION_ERROR", "请检查输入格式"), request_id)
            except ValidationError:
                response = error_response(AccessError(422, "VALIDATION_ERROR", "请检查输入格式"), request_id)
            except (AccessError, AuthError, TenantError) as error:
                response = error_response(error, request_id)
            except pymysql.MySQLError:
                if self.auth_error_mapping:
                    error = AccessError(
                        503, AUTH_UNAVAILABLE_CODE, AUTH_UNAVAILABLE_MESSAGE,
                    )
                else:
                    error = AccessError(503, "SERVICE_UNAVAILABLE", "服务暂不可用")
                response = error_response(error, request_id)
            response.headers["X-Request-ID"] = request_id
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

        return guarded


def request_id_for(request: Request) -> str:
    candidate = request.headers.get("x-request-id")
    request_id = str(uuid4())
    if candidate:
        try:
            request_id = str(UUID(candidate))
        except ValueError:
            pass
    request.state.request_id = request_id
    return request_id


def error_response(error, request_id: str) -> JSONResponse:
    headers = None
    retry_after = getattr(error, "retry_after", None)
    if retry_after is not None:
        headers = {"Retry-After": str(retry_after)}
    body = {"code": error.code, "message": str(error), "requestId": request_id}
    details = getattr(error, "details", None)
    if details is not None:
        body["details"] = details
    return JSONResponse(body, status_code=error.status, headers=headers)
