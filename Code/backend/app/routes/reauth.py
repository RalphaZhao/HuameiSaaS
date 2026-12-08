from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.models.security import (
    ReauthChallenge,
    ReauthChallengeCreate,
    ReauthVerifyRequest,
    ReauthVerifyResponse,
)
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.reauth import ReauthService


def get_service(request: Request) -> ReauthService:
    service = request.app.state.reauth_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "复核服务暂不可用")
    return service


Service = Annotated[ReauthService, Depends(get_service)]
router = APIRouter(prefix="/auth/reauth", route_class=AccessRoute, tags=["高风险复核"])


@router.post("/challenges", response_model=ReauthChallenge, status_code=201)
def create_challenge(
    data: ReauthChallengeCreate, service: Service, request: Request,
) -> ReauthChallenge:
    return service.create_challenge(
        data, request.cookies.get(PLATFORM_COOKIE), request.cookies.get(TENANT_COOKIE),
        request.state.request_id,
    )


@router.get("/challenges/{challenge_id}", response_model=ReauthChallenge)
def get_challenge(
    challenge_id: UUID, service: Service, request: Request,
    surface: Annotated[str | None, Query()] = None,
) -> ReauthChallenge:
    return service.challenge(
        str(challenge_id), surface, request.cookies.get(PLATFORM_COOKIE),
        request.cookies.get(TENANT_COOKIE),
    )


@router.post("/challenges/{challenge_id}/verify", response_model=ReauthVerifyResponse)
def verify_challenge(
    challenge_id: UUID, data: ReauthVerifyRequest, service: Service, request: Request,
) -> ReauthVerifyResponse:
    if str(challenge_id) != str(data.challenge_id):
        raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
    return service.verify(
        data, request.cookies.get(PLATFORM_COOKIE), request.cookies.get(TENANT_COOKIE),
        request.state.request_id,
    )
