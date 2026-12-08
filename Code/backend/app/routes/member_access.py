from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.models.access import (
    MemberCreate, MemberCreateResult, MemberInvitationRenew, MemberList, MemberScopeReplace,
    MemberStatusChange, MemberUpdate, MemberView,
)
from app.routes.access_common import AccessRoute
from app.services.access import AccessError
from app.services.members import MemberService


def get_member_service(request: Request) -> MemberService:
    service = request.app.state.member_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "成员服务暂不可用")
    return service


Members = Annotated[MemberService, Depends(get_member_service)]
tenant_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["租户成员"])
platform_tenant_router = APIRouter(
    prefix="/platform/tenants/{tenant_id}", route_class=AccessRoute, tags=["平台租户成员"],
)


@tenant_router.get("/members", response_model=MemberList)
def tenant_members(
    service: Members, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> MemberList:
    from app.routes.tenant_auth import COOKIE
    return service.list_members(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id,
        query=q, status=status, page=page, page_size=page_size,
    )


@tenant_router.get("/members/{member_id}", response_model=MemberView)
def tenant_member_detail(member_id: UUID, service: Members, request: Request) -> MemberView:
    from app.routes.tenant_auth import COOKIE
    return service.member_detail(
        "", str(member_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id,
    )


@tenant_router.post("/members", response_model=MemberCreateResult, status_code=201)
def tenant_create_member(
    data: MemberCreate, request: Request, response: Response, service: Members,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> MemberCreateResult:
    from app.routes.tenant_auth import COOKIE
    result, replayed = service.create_member(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id,
        idempotency_key=str(idempotency_key), data=data,
    )
    response.status_code = 200 if replayed else 201
    return result


@tenant_router.patch("/members/{member_id}", response_model=MemberView)
def tenant_update_member(
    member_id: UUID, data: MemberUpdate, service: Members, request: Request,
) -> MemberView:
    from app.routes.tenant_auth import COOKIE
    return service.update_member(
        "", str(member_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.post("/members/{member_id}/invitations", response_model=MemberCreateResult)
def tenant_renew_invitation(
    member_id: UUID, data: MemberInvitationRenew, service: Members, request: Request,
):
    from app.routes.tenant_auth import COOKIE
    return service.renew_invitation(
        "", str(member_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.post("/members/{member_id}/status", response_model=MemberView)
def tenant_member_status(
    member_id: UUID, data: MemberStatusChange, service: Members, request: Request,
) -> MemberView:
    from app.routes.tenant_auth import COOKIE
    return service.change_member_status(
        "", str(member_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.put("/members/{member_id}/scope", response_model=MemberView)
def tenant_member_scope(
    member_id: UUID, data: MemberScopeReplace, service: Members, request: Request,
) -> MemberView:
    from app.routes.tenant_auth import COOKIE
    return service.replace_scope(
        "", str(member_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.get("/members", response_model=MemberList)
def platform_members(
    tenant_id: UUID, service: Members, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> MemberList:
    from app.routes.auth import COOKIE
    return service.list_members(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, query=q, status=status, page=page, page_size=page_size,
    )


@platform_tenant_router.get("/members/{member_id}", response_model=MemberView)
def platform_member_detail(
    tenant_id: UUID, member_id: UUID, service: Members, request: Request,
) -> MemberView:
    from app.routes.auth import COOKIE
    return service.member_detail(
        str(tenant_id), str(member_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id,
    )


@platform_tenant_router.post("/members", response_model=MemberCreateResult, status_code=201)
def platform_create_member(
    tenant_id: UUID, data: MemberCreate, request: Request, response: Response, service: Members,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> MemberCreateResult:
    from app.routes.auth import COOKIE
    result, replayed = service.create_member(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, idempotency_key=str(idempotency_key), data=data,
    )
    response.status_code = 200 if replayed else 201
    return result


@platform_tenant_router.patch("/members/{member_id}", response_model=MemberView)
def platform_update_member(
    tenant_id: UUID, member_id: UUID, data: MemberUpdate, service: Members, request: Request,
) -> MemberView:
    from app.routes.auth import COOKIE
    return service.update_member(
        str(tenant_id), str(member_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.post("/members/{member_id}/invitations", response_model=MemberCreateResult)
def platform_renew_invitation(
    tenant_id: UUID, member_id: UUID, data: MemberInvitationRenew,
    service: Members, request: Request,
):
    from app.routes.auth import COOKIE
    return service.renew_invitation(
        str(tenant_id), str(member_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.post("/members/{member_id}/status", response_model=MemberView)
def platform_member_status(
    tenant_id: UUID, member_id: UUID, data: MemberStatusChange,
    service: Members, request: Request,
) -> MemberView:
    from app.routes.auth import COOKIE
    return service.change_member_status(
        str(tenant_id), str(member_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.put("/members/{member_id}/scope", response_model=MemberView)
def platform_member_scope(
    tenant_id: UUID, member_id: UUID, data: MemberScopeReplace,
    service: Members, request: Request,
) -> MemberView:
    from app.routes.auth import COOKIE
    return service.replace_scope(
        str(tenant_id), str(member_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )