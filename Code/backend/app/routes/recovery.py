from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.models.security import (
    RecoveryCapabilities,
    RecoveryCompleteRequest,
    RecoveryRequestInput,
)
from app.routes.access_common import AccessRoute
from app.services.access import AccessError
from app.services.recovery import RecoveryService


def get_service(request: Request) -> RecoveryService:
    service = request.app.state.recovery_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "找回服务暂不可用")
    return service


Service = Annotated[RecoveryService, Depends(get_service)]
router = APIRouter(prefix="/auth/recovery", route_class=AccessRoute, tags=["密码找回"])


@router.get("/capabilities", response_model=RecoveryCapabilities)
def capabilities(
    service: Service,
    tenant_code: Annotated[str | None, Query(alias="tenantCode")] = None,
) -> RecoveryCapabilities:
    return service.capabilities(tenant_code)


@router.post("/requests", status_code=202)
def request_recovery(data: RecoveryRequestInput, service: Service, request: Request) -> dict:
    service.request(data, request.state.request_id)
    return {"accepted": True}


@router.post("/complete", status_code=204)
def complete_recovery(data: RecoveryCompleteRequest, service: Service, request: Request) -> Response:
    service.complete(data, request.state.request_id)
    return Response(status_code=204)
