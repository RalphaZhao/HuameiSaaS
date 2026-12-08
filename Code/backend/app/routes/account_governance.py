from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.models.governance import (
    AccountBindingsReplace,
    AccountCreate,
    AccountList,
    AccountStatusChange,
    AccountUpdate,
    PlatformAccount,
)
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE
from app.services.account_governance import AccountGovernanceService
from app.services.access import AccessError


def get_service(request: Request) -> AccountGovernanceService:
    service = request.app.state.account_governance_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "平台账号服务暂不可用")
    return service


Service = Annotated[AccountGovernanceService, Depends(get_service)]
router = APIRouter(prefix="/platform/accounts", route_class=AccessRoute, tags=["平台账号治理"])


@router.get("", response_model=AccountList)
def list_accounts(
    service: Service, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    role_id: Annotated[str | None, Query(alias="roleId")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> AccountList:
    return service.list_accounts(
        request.cookies.get(COOKIE), query=q, status=status, role_id=role_id,
        page=page, page_size=page_size,
    )


@router.get("/{account_id}", response_model=PlatformAccount)
def account_detail(account_id: UUID, service: Service, request: Request) -> PlatformAccount:
    return service.detail(str(account_id), request.cookies.get(COOKIE))


@router.post("", response_model=PlatformAccount, status_code=201)
def create_account(
    data: AccountCreate, service: Service, request: Request, response: Response,
    idempotency_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> PlatformAccount:
    result, replayed = service.create_account(
        request.cookies.get(COOKIE), str(idempotency_key) if idempotency_key else None,
        request.state.request_id, data,
    )
    response.status_code = 200 if replayed else 201
    return result


@router.patch("/{account_id}", response_model=PlatformAccount)
def update_account(
    account_id: UUID, data: AccountUpdate, service: Service, request: Request,
) -> PlatformAccount:
    return service.update_profile(
        str(account_id), request.cookies.get(COOKIE), request.state.request_id, data,
    )


@router.post("/{account_id}/status", response_model=PlatformAccount)
def change_account_status(
    account_id: UUID, data: AccountStatusChange, service: Service, request: Request,
) -> PlatformAccount:
    return service.change_status(
        str(account_id), request.cookies.get(COOKIE), request.state.request_id, data,
    )


@router.put("/{account_id}/role-bindings", response_model=PlatformAccount)
@router.put("/{account_id}/roles", response_model=PlatformAccount, include_in_schema=False)
def replace_account_bindings(
    account_id: UUID, data: AccountBindingsReplace, service: Service, request: Request,
) -> PlatformAccount:
    return service.replace_bindings(
        str(account_id), request.cookies.get(COOKIE), request.state.request_id, data,
    )