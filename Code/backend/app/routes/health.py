from typing import Literal

from fastapi import APIRouter, Request
from app.models.tenants import ApiModel


router = APIRouter()


class HealthResponse(ApiModel):
    status: Literal["ok"]
    authentication_ready: bool
    invitation_delivery_ready: bool
    recovery_delivery_ready: bool


@router.get("/health")
async def get_health(request: Request) -> HealthResponse:
    return HealthResponse(
        status="ok",
        authentication_ready=request.app.state.settings.authentication_ready,
        invitation_delivery_ready=request.app.state.settings.invitation_delivery_ready,
        recovery_delivery_ready=request.app.state.settings.recovery_delivery_ready,
    )
