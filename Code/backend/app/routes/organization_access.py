from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.models.access import (
    DepartmentCreate, DepartmentList, DepartmentUpdate, DepartmentView, EntityStatusChange,
    OrganizationCreate, OrganizationList, OrganizationUpdate, OrganizationView,
    PlatformOverview, StoreCreate, StoreList, StoreUpdate, StoreView, TenantOverview,
    WorkspaceResponse,
)
from app.routes.access_common import AccessRoute
from app.services.access import AccessError
from app.services.departments import DepartmentService
from app.services.organizations import OrganizationService
from app.services.workspaces import WorkspaceService


def get_workspace_service(request: Request) -> WorkspaceService:
    service = request.app.state.workspace_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "工作区服务暂不可用")
    return service


def get_organization_service(request: Request) -> OrganizationService:
    service = request.app.state.organization_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "组织服务暂不可用")
    return service


def get_department_service(request: Request) -> DepartmentService:
    service = request.app.state.department_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "部门服务暂不可用")
    return service


Workspace = Annotated[WorkspaceService, Depends(get_workspace_service)]
Organizations = Annotated[OrganizationService, Depends(get_organization_service)]
Departments = Annotated[DepartmentService, Depends(get_department_service)]


tenant_router = APIRouter(prefix="/tenant", route_class=AccessRoute, tags=["租户工作区"])
platform_access_router = APIRouter(prefix="/platform", route_class=AccessRoute, tags=["平台租户工作区"])
platform_tenant_router = APIRouter(
    prefix="/platform/tenants/{tenant_id}", route_class=AccessRoute, tags=["平台租户工作区"],
)


@tenant_router.get("/workspace", response_model=WorkspaceResponse)
def tenant_workspace(service: Workspace, request: Request) -> WorkspaceResponse:
    from app.routes.tenant_auth import SessionToken
    return service.tenant_workspace(request.cookies.get("huamei_tenant_session"))


@tenant_router.get("/overview", response_model=TenantOverview)
def tenant_overview(service: Workspace, request: Request) -> TenantOverview:
    return service.tenant_overview(request.cookies.get("huamei_tenant_session"))


@platform_access_router.get("/overview", response_model=PlatformOverview)
def platform_overview(service: Workspace, request: Request) -> PlatformOverview:
    from app.routes.auth import COOKIE
    return service.platform_overview(request.cookies.get(COOKIE))


@platform_tenant_router.get("/workspace", response_model=WorkspaceResponse)
def platform_tenant_workspace(
    tenant_id: UUID, service: Workspace, request: Request,
) -> WorkspaceResponse:
    from app.routes.auth import COOKIE
    return service.platform_tenant_workspace(
        str(tenant_id), request.cookies.get(COOKIE), request.state.request_id,
    )


@tenant_router.get("/organizations", response_model=OrganizationList)
def tenant_organizations(
    service: Organizations, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> OrganizationList:
    from app.routes.tenant_auth import COOKIE
    return service.list_organizations(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id,
        query=q, status=status, page=page, page_size=page_size,
    )


@tenant_router.get("/organizations/{organization_id}", response_model=OrganizationView)
def tenant_organization_detail(
    organization_id: UUID, service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.tenant_auth import COOKIE
    return service.organization_detail(
        "", str(organization_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id,
    )


@tenant_router.post("/organizations", response_model=OrganizationView, status_code=201)
def tenant_create_organization(
    data: OrganizationCreate, service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.tenant_auth import COOKIE
    return service.create_organization(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id, data=data,
    )


@tenant_router.patch("/organizations/{organization_id}", response_model=OrganizationView)
def tenant_update_organization(
    organization_id: UUID, data: OrganizationUpdate, service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.tenant_auth import COOKIE
    return service.update_organization(
        "", str(organization_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.post("/organizations/{organization_id}/status", response_model=OrganizationView)
def tenant_status_organization(
    organization_id: UUID, data: EntityStatusChange, service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.tenant_auth import COOKIE
    return service.change_organization_status(
        "", str(organization_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.get("/stores", response_model=StoreList)
def tenant_stores(
    service: Organizations, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> StoreList:
    from app.routes.tenant_auth import COOKIE
    return service.list_stores(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id,
        query=q, status=status, page=page, page_size=page_size,
    )


@tenant_router.get("/stores/{store_id}", response_model=StoreView)
def tenant_store_detail(store_id: UUID, service: Organizations, request: Request) -> StoreView:
    from app.routes.tenant_auth import COOKIE
    return service.store_detail(
        "", str(store_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id,
    )


@tenant_router.post("/stores", response_model=StoreView, status_code=201)
def tenant_create_store(data: StoreCreate, service: Organizations, request: Request) -> StoreView:
    from app.routes.tenant_auth import COOKIE
    return service.create_store(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id, data=data,
    )


@tenant_router.patch("/stores/{store_id}", response_model=StoreView)
def tenant_update_store(
    store_id: UUID, data: StoreUpdate, service: Organizations, request: Request,
) -> StoreView:
    from app.routes.tenant_auth import COOKIE
    return service.update_store(
        "", str(store_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.post("/stores/{store_id}/status", response_model=StoreView)
def tenant_status_store(
    store_id: UUID, data: EntityStatusChange, service: Organizations, request: Request,
) -> StoreView:
    from app.routes.tenant_auth import COOKIE
    return service.change_store_status(
        "", str(store_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.get("/departments", response_model=DepartmentList)
def tenant_departments(
    service: Departments, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> DepartmentList:
    from app.routes.tenant_auth import COOKIE
    return service.list_departments(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id,
        query=q, status=status, page=page, page_size=page_size,
    )


@tenant_router.get("/departments/{department_id}", response_model=DepartmentView)
def tenant_department_detail(
    department_id: UUID, service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.tenant_auth import COOKIE
    return service.department_detail(
        "", str(department_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id,
    )


@tenant_router.post("/departments", response_model=DepartmentView, status_code=201)
def tenant_create_department(
    data: DepartmentCreate, service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.tenant_auth import COOKIE
    return service.create_department(
        "", request.cookies.get(COOKIE), platform=False, request_id=request.state.request_id, data=data,
    )


@tenant_router.patch("/departments/{department_id}", response_model=DepartmentView)
def tenant_update_department(
    department_id: UUID, data: DepartmentUpdate, service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.tenant_auth import COOKIE
    return service.update_department(
        "", str(department_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@tenant_router.post("/departments/{department_id}/status", response_model=DepartmentView)
def tenant_status_department(
    department_id: UUID, data: EntityStatusChange, service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.tenant_auth import COOKIE
    return service.change_department_status(
        "", str(department_id), request.cookies.get(COOKIE), platform=False,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.get("/organizations", response_model=OrganizationList)
def platform_organizations(
    tenant_id: UUID, service: Organizations, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> OrganizationList:
    from app.routes.auth import COOKIE
    return service.list_organizations(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, query=q, status=status, page=page, page_size=page_size,
    )


@platform_tenant_router.get("/organizations/{organization_id}", response_model=OrganizationView)
def platform_organization_detail(
    tenant_id: UUID, organization_id: UUID, service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.auth import COOKIE
    return service.organization_detail(
        str(tenant_id), str(organization_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id,
    )


@platform_tenant_router.post("/organizations", response_model=OrganizationView, status_code=201)
def platform_create_organization(
    tenant_id: UUID, data: OrganizationCreate, service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.auth import COOKIE
    return service.create_organization(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.patch("/organizations/{organization_id}", response_model=OrganizationView)
def platform_update_organization(
    tenant_id: UUID, organization_id: UUID, data: OrganizationUpdate,
    service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.auth import COOKIE
    return service.update_organization(
        str(tenant_id), str(organization_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.post("/organizations/{organization_id}/status", response_model=OrganizationView)
def platform_status_organization(
    tenant_id: UUID, organization_id: UUID, data: EntityStatusChange,
    service: Organizations, request: Request,
) -> OrganizationView:
    from app.routes.auth import COOKIE
    return service.change_organization_status(
        str(tenant_id), str(organization_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.get("/stores", response_model=StoreList)
def platform_stores(
    tenant_id: UUID, service: Organizations, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> StoreList:
    from app.routes.auth import COOKIE
    return service.list_stores(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, query=q, status=status, page=page, page_size=page_size,
    )


@platform_tenant_router.get("/stores/{store_id}", response_model=StoreView)
def platform_store_detail(
    tenant_id: UUID, store_id: UUID, service: Organizations, request: Request,
) -> StoreView:
    from app.routes.auth import COOKIE
    return service.store_detail(
        str(tenant_id), str(store_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id,
    )


@platform_tenant_router.post("/stores", response_model=StoreView, status_code=201)
def platform_create_store(
    tenant_id: UUID, data: StoreCreate, service: Organizations, request: Request,
) -> StoreView:
    from app.routes.auth import COOKIE
    return service.create_store(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.patch("/stores/{store_id}", response_model=StoreView)
def platform_update_store(
    tenant_id: UUID, store_id: UUID, data: StoreUpdate, service: Organizations, request: Request,
) -> StoreView:
    from app.routes.auth import COOKIE
    return service.update_store(
        str(tenant_id), str(store_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.post("/stores/{store_id}/status", response_model=StoreView)
def platform_status_store(
    tenant_id: UUID, store_id: UUID, data: EntityStatusChange,
    service: Organizations, request: Request,
) -> StoreView:
    from app.routes.auth import COOKIE
    return service.change_store_status(
        str(tenant_id), str(store_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.get("/departments", response_model=DepartmentList)
def platform_departments(
    tenant_id: UUID, service: Departments, request: Request,
    q: Annotated[str, Query(max_length=200)] = "",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> DepartmentList:
    from app.routes.auth import COOKIE
    return service.list_departments(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, query=q, status=status, page=page, page_size=page_size,
    )


@platform_tenant_router.get("/departments/{department_id}", response_model=DepartmentView)
def platform_department_detail(
    tenant_id: UUID, department_id: UUID, service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.auth import COOKIE
    return service.department_detail(
        str(tenant_id), str(department_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id,
    )


@platform_tenant_router.post("/departments", response_model=DepartmentView, status_code=201)
def platform_create_department(
    tenant_id: UUID, data: DepartmentCreate, service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.auth import COOKIE
    return service.create_department(
        str(tenant_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.patch("/departments/{department_id}", response_model=DepartmentView)
def platform_update_department(
    tenant_id: UUID, department_id: UUID, data: DepartmentUpdate,
    service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.auth import COOKIE
    return service.update_department(
        str(tenant_id), str(department_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


@platform_tenant_router.post("/departments/{department_id}/status", response_model=DepartmentView)
def platform_status_department(
    tenant_id: UUID, department_id: UUID, data: EntityStatusChange,
    service: Departments, request: Request,
) -> DepartmentView:
    from app.routes.auth import COOKIE
    return service.change_department_status(
        str(tenant_id), str(department_id), request.cookies.get(COOKIE), platform=True,
        request_id=request.state.request_id, data=data,
    )


