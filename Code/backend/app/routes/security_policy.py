from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request

from app.models.security import PolicyUpdate, SecurityPolicyResponse
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.security_policy import SecurityPolicyService


def get_service(request: Request) -> SecurityPolicyService:
    service = request.app.state.security_policy_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "安全策略服务暂不可用")
    return service


Service = Annotated[SecurityPolicyService, __import__("fastapi").Depends(get_service)]
platform_router = APIRouter(prefix="/platform", route_class=AccessRoute, tags=["平台安全策略"])
tenant_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["租户安全策略"])


@platform_router.get("/security/policy", response_model=SecurityPolicyResponse)
def platform_policy(service: Service, request: Request) -> SecurityPolicyResponse:
    return service.platform_policy(request.cookies.get(PLATFORM_COOKIE))


@platform_router.put("/security/policy", response_model=SecurityPolicyResponse)
def update_platform_policy(
    data: PolicyUpdate, service: Service, request: Request,
    proof: Annotated[str | None, Header(alias="X-Reauth-Proof")] = None,
) -> SecurityPolicyResponse:
    return service.update_platform(
        request.cookies.get(PLATFORM_COOKIE), data, proof, request.state.request_id,
        request.method, request.url.path,
    )


@platform_router.get("/tenants/{tenant_id}/security/policy", response_model=SecurityPolicyResponse)
def platform_tenant_policy(
    tenant_id: UUID, service: Service, request: Request,
) -> SecurityPolicyResponse:
    return service.tenant_policy_for_platform(
        str(tenant_id), request.cookies.get(PLATFORM_COOKIE),
    )


@platform_router.put("/tenants/{tenant_id}/security/policy", response_model=SecurityPolicyResponse)
def update_platform_tenant_policy(
    tenant_id: UUID, data: PolicyUpdate, service: Service, request: Request,
    proof: Annotated[str | None, Header(alias="X-Reauth-Proof")] = None,
) -> SecurityPolicyResponse:
    return service.update_tenant_for_platform(
        str(tenant_id), request.cookies.get(PLATFORM_COOKIE), data, proof,
        request.state.request_id, request.method, request.url.path,
    )


@tenant_router.get("/security/policy", response_model=SecurityPolicyResponse)
def tenant_policy(service: Service, request: Request) -> SecurityPolicyResponse:
    return service.tenant_policy(request.cookies.get(TENANT_COOKIE))


@tenant_router.put("/security/policy", response_model=SecurityPolicyResponse)
def update_tenant_policy(
    data: PolicyUpdate, service: Service, request: Request,
    proof: Annotated[str | None, Header(alias="X-Reauth-Proof")] = None,
) -> SecurityPolicyResponse:
    return service.update_tenant(
        request.cookies.get(TENANT_COOKIE), data, proof, request.state.request_id,
        request.method, request.url.path,
    )
