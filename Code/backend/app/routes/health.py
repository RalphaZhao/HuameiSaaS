from typing import Literal

from fastapi import APIRouter, Request
from app.models.tenants import ApiModel


router = APIRouter()


class HealthResponse(ApiModel):
    status: Literal["ok"]
    invitation_delivery_ready: bool


@router.get("/health")
async def get_health(request: Request) -> HealthResponse:
    return HealthResponse(
        status="ok",
        invitation_delivery_ready=request.app.state.settings.invitation_delivery_ready,
    )
