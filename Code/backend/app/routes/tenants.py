from collections.abc import Callable
from typing import Annotated
from uuid import UUID, uuid4

import pymysql
from fastapi import APIRouter, Cookie, Depends, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.config import Settings
from app.models.tenants import (
    CapabilitiesResponse,
    OnboardingRequest,
    OnboardingResult,
    TenantDetail,
    TenantList,
    TenantResponse,
    TenantStatus,
    TenantStatusRequest,
    TenantUpdateRequest,
)
from app.routes.auth import COOKIE
from app.services.auth import AuthError
from app.services.tenants import TenantError, TenantService


SessionToken = Annotated[str | None, Cookie(alias=COOKIE)]
WRITE_METHODS = frozenset({"POST", "PATCH"})


def get_service(request: Request) -> TenantService:
    service = request.app.state.tenant_service
    if service is None:
        raise TenantError(503, "TENANT_SERVICE_UNAVAILABLE", "租户服务暂不可用")
    return service


Service = Annotated[TenantService, Depends(get_service)]


class TenantRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            request_id = _request_id(request)
            try:
                if request.method in WRITE_METHODS:
                    settings: Settings = request.app.state.settings
                    if request.headers.get("origin") not in settings.allowed_auth_origins:
                        raise TenantError(403, "FORBIDDEN_ORIGIN", "请求来源未获授权")
                    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type != "application/json":
                        raise TenantError(415, "UNSUPPORTED_MEDIA_TYPE", "请求必须使用 JSON 格式")
                response = await handle(request)
            except RequestValidationError:
                response = _error(TenantError(422, "VALIDATION_ERROR", "请检查输入格式"), request_id)
            except ValidationError:
                response = _error(TenantError(422, "VALIDATION_ERROR", "请检查输入格式"), request_id)
            except (TenantError, AuthError) as error:
                response = _error(error, request_id)
            except pymysql.MySQLError:
                response = _error(
                    TenantError(503, "TENANT_SERVICE_UNAVAILABLE", "租户服务暂不可用"), request_id,
                )
            response.headers["X-Request-ID"] = request_id
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

        return guarded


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


def _error(error: TenantError | AuthError, request_id: str) -> JSONResponse:
    return JSONResponse(
        {"code": error.code, "message": str(error), "requestId": request_id},
        status_code=error.status,
    )


router = APIRouter(prefix="/platform", route_class=TenantRoute, tags=["平台租户"])


@router.get("/capabilities", response_model=CapabilitiesResponse)
def capabilities(service: Service, token: SessionToken = None) -> CapabilitiesResponse:
    return service.capabilities(token)


@router.get("/tenants", response_model=TenantList)
def list_tenants(
    service: Service,
    token: SessionToken = None,
    q: Annotated[str, Query(max_length=200)] = "",
    status: TenantStatus | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> TenantList:
    return service.list_tenants(token, q, status, page, page_size)


@router.get("/tenants/{tenant_id}", response_model=TenantDetail)
def tenant_detail(service: Service, tenant_id: UUID, token: SessionToken = None) -> TenantDetail:
    return service.detail(token, str(tenant_id))


@router.post("/tenants", response_model=OnboardingResult, status_code=201)
def onboard_tenant(
    data: OnboardingRequest,
    request: Request,
    response: Response,
    service: Service,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    token: SessionToken = None,
) -> OnboardingResult:
    result, replayed = service.onboard(token, idempotency_key, request.state.request_id, data)
    response.status_code = 200 if replayed else 201
    return result


@router.patch("/tenants/{tenant_id}", response_model=TenantResponse)
def update_tenant(
    tenant_id: UUID, data: TenantUpdateRequest, request: Request,
    service: Service, token: SessionToken = None,
) -> TenantResponse:
    return service.update(token, str(tenant_id), request.state.request_id, data)


@router.post("/tenants/{tenant_id}/status", response_model=TenantResponse)
def change_tenant_status(
    tenant_id: UUID, data: TenantStatusRequest, request: Request,
    service: Service, token: SessionToken = None,
) -> TenantResponse:
    return service.change_status(token, str(tenant_id), request.state.request_id, data)