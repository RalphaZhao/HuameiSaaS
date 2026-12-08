from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BeforeValidator, Field, StringConstraints, model_validator

from app.models.auth import Username
from app.models.tenants import ApiModel, Code, ContactName, DateValue, DisplayName, Reason, RequestModel


MemberStatus = Literal["invited", "active", "disabled"]
EntityStatus = Literal["active", "disabled"]
ScopeType = Literal["tenant", "organization", "store", "department"]
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]
DeliveryProvider = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
UuidValue = Annotated[UUID, BeforeValidator(lambda value: UUID(value) if isinstance(value, str) else value)]


class TenantAccount(ApiModel):
    id: UUID
    username: str
    display_name: str


class TenantContext(ApiModel):
    id: UUID
    code: str
    name: str
    status: str


class AccessPermissions(ApiModel):
    actions: list[str]
    can_read_organizations: bool
    can_manage_organizations: bool
    can_create_organizations: bool
    can_read_stores: bool
    can_manage_stores: bool
    can_read_departments: bool
    can_manage_departments: bool
    can_read_members: bool
    can_manage_members: bool


class VisibleScope(ApiModel):
    role_id: UuidValue | None = None
    role_name: str | None = None
    role_version: int | None = None
    status: str | None = None
    scope_type: Literal["tenant", "organization", "store", "department"] = "organization"
    organization_id: UuidValue | None = None
    store_id: UuidValue | None = None
    department_id: UuidValue | None = None


class TenantLoginRequest(RequestModel):
    tenant_code: Code
    username: Username
    password: Password


class TenantAccessResponse(ApiModel):
    account: TenantAccount
    tenant: TenantContext
    permissions: AccessPermissions
    visible_scopes: list[VisibleScope]


class TenantMeResponse(ApiModel):
    account: TenantAccount
    tenant: TenantContext
    permissions: AccessPermissions
    visible_scopes: list[VisibleScope]


class TenantSession(ApiModel):
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    user_agent: str | None
    current: bool


class TenantSessionsResponse(ApiModel):
    items: list[TenantSession]


class InvitationVerifyRequest(RequestModel):
    token: Annotated[str, StringConstraints(min_length=32, max_length=128)]


class InvitationVerifyResponse(ApiModel):
    tenant: TenantContext
    username: str
    display_name: str
    expires_at: datetime


class InvitationActivateRequest(RequestModel):
    token: Annotated[str, StringConstraints(min_length=32, max_length=128)]
    password: Password


class WorkspaceResponse(ApiModel):
    account: TenantAccount
    tenant: TenantContext
    permissions: AccessPermissions
    visible_scopes: list[VisibleScope]


class TenantOverview(ApiModel):
    tenant: TenantContext
    organizations: int
    stores: int
    departments: int
    members: int


class PlatformOverview(ApiModel):
    tenants: int
    trial_tenants: int
    active_tenants: int
    organizations: int
    stores: int
    departments: int
    members: int


class OrganizationCreate(RequestModel):
    code: Code
    name: DisplayName


class OrganizationUpdate(RequestModel):
    version: Annotated[int, Field(ge=1)]
    code: Code
    name: DisplayName


class EntityStatusChange(RequestModel):
    version: Annotated[int, Field(ge=1)]
    status: EntityStatus
    reason: Reason


class StoreCreate(RequestModel):
    organization_id: UuidValue
    code: Code
    name: DisplayName
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    confirmed_by: ContactName


class StoreUpdate(RequestModel):
    version: Annotated[int, Field(ge=1)]
    organization_id: UuidValue
    code: Code
    name: DisplayName
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    confirmed_by: ContactName


class DepartmentCreate(RequestModel):
    organization_id: UuidValue
    store_id: UuidValue | None = None
    code: Code
    name: DisplayName
    scope: Literal["organization", "store"]

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.scope == "store") != (self.store_id is not None):
            raise ValueError("部门作用域与门店归属不一致")
        return self


class DepartmentUpdate(DepartmentCreate):
    version: Annotated[int, Field(ge=1)]


class OrganizationView(ApiModel):
    id: UUID
    tenant_id: UUID
    code: str
    name: str
    status: EntityStatus
    effective_status: str
    version: int


class StoreView(ApiModel):
    id: UUID
    tenant_id: UUID
    organization_id: UuidValue
    code: str
    name: str
    address: str
    confirmed_by: str
    status: EntityStatus
    effective_status: str
    version: int


class DepartmentView(ApiModel):
    id: UUID
    tenant_id: UUID
    organization_id: UuidValue
    store_id: UUID | None
    code: str
    name: str
    scope: Literal["organization", "store"]
    status: EntityStatus
    effective_status: str
    version: int


class OrganizationList(ApiModel):
    items: list[OrganizationView]
    total: int
    page: int
    page_size: int


class StoreList(ApiModel):
    items: list[StoreView]
    total: int
    page: int
    page_size: int


class DepartmentList(ApiModel):
    items: list[DepartmentView]
    total: int
    page: int
    page_size: int


class InvitationView(ApiModel):
    id: UUID
    status: str
    expires_at: datetime | None
    delivered_at: datetime | None
    delivery_provider: str | None


class MemberView(ApiModel):
    id: UUID
    tenant_id: UUID
    username: str
    display_name: str
    contact: str
    status: MemberStatus
    version: int
    is_initial_admin: bool = False
    invitation: InvitationView | None
    scopes: list[VisibleScope]


class MemberList(ApiModel):
    items: list[MemberView]
    total: int
    page: int
    page_size: int


class MemberCreate(RequestModel):
    username: Username
    display_name: ContactName
    contact: ContactName
    role_id: UuidValue
    scope_type: ScopeType = "organization"
    organization_id: UuidValue | None = None
    store_id: UuidValue | None = None
    department_id: UuidValue | None = None
    valid_until: DateValue | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        _validate_scope(self.scope_type, self.organization_id, self.store_id, self.department_id)
        return self


class MemberUpdate(RequestModel):
    version: Annotated[int, Field(ge=1)]
    display_name: ContactName
    contact: ContactName


class MemberStatusChange(RequestModel):
    version: Annotated[int, Field(ge=1)]
    status: Literal["active", "disabled"]
    reason: Reason


class MemberInvitationRenew(RequestModel):
    version: Annotated[int, Field(ge=1)]
    delivery_provider: DeliveryProvider | None = None


class MemberScopeReplace(RequestModel):
    version: Annotated[int, Field(ge=1)]
    role_id: UuidValue
    scope_type: ScopeType = "organization"
    organization_id: UuidValue | None = None
    store_id: UuidValue | None = None
    department_id: UuidValue | None = None
    valid_until: DateValue | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        _validate_scope(self.scope_type, self.organization_id, self.store_id, self.department_id)
        return self


def _validate_scope(scope_type: str, organization_id: UUID | None, store_id: UUID | None, department_id: UUID | None) -> None:
    if scope_type == "tenant" and any((organization_id, store_id, department_id)):
        raise ValueError("租户级范围不能携带机构、门店或部门")
    if scope_type == "organization" and (organization_id is None or store_id or department_id):
        raise ValueError("机构范围必须且只能指定机构")
    if scope_type == "store" and (organization_id is None or store_id is None or department_id):
        raise ValueError("门店范围必须且只能指定机构和门店")
    if scope_type == "department" and (organization_id is None or store_id is None or department_id is None):
        raise ValueError("部门范围必须指定机构、门店和部门")


class MemberCreateResult(ApiModel):
    member: MemberView
    invitation: InvitationView
