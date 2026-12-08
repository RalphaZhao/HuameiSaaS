from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BeforeValidator, Field, StringConstraints, model_validator

from app.models.auth import Username
from app.models.tenants import ApiModel, ContactName, DisplayName, Reason, RequestModel

RoleSurface = Literal["platform", "tenant_template", "tenant_custom"]
RoleStatus = Literal["active", "disabled"]
AccountStatus = Literal["active", "disabled"]
GrantStatus = Literal["pending", "effective", "expired", "revoked"]
UuidValue = Annotated[UUID, BeforeValidator(lambda value: UUID(value) if isinstance(value, str) else value)]
DateTimeValue = Annotated[datetime, BeforeValidator(lambda value: datetime.fromisoformat(value) if isinstance(value, str) else value)]
ActionCodes = Annotated[list[str], Field(default_factory=list)]


def _surface(value: Any) -> Any:
    return {"tenantTemplate": "tenant_template", "tenantCustom": "tenant_custom"}.get(value, value)


NormalizedSurface = Annotated[RoleSurface, BeforeValidator(_surface)]


class PermissionAction(ApiModel):
    code: str
    name: str
    description: str
    risk: Literal["low", "medium", "high"]
    surface: RoleSurface
    high_risk: bool


class ActionList(ApiModel):
    items: list[PermissionAction]


class RoleSummary(ApiModel):
    id: UUID
    code: str
    name: str
    surface: RoleSurface
    version: int


class PlatformRoleBinding(ApiModel):
    id: UUID | None = None
    role: RoleSummary
    tenant_id: UUID | None = None
    scope_type: str = "tenant"
    organization_id: UUID | None = None
    store_id: UUID | None = None
    department_id: UUID | None = None
    status: Literal["active", "revoked"] = "active"


class PlatformAccount(ApiModel):
    id: UUID
    username: str
    display_name: str
    contact: str
    status: AccountStatus
    version: int
    auth_epoch: int
    last_admin: bool
    roles: list[PlatformRoleBinding]
    bindings: list[PlatformRoleBinding]
    created_at: datetime
    last_login_at: datetime | None


class AccountPermissions(ApiModel):
    can_create: bool
    can_update: bool
    can_change_status: bool
    can_bind_roles: bool


class AccountList(ApiModel):
    items: list[PlatformAccount]
    total: int
    page: int
    page_size: int
    permissions: AccountPermissions


class AccountCreate(RequestModel):
    username: Username
    display_name: ContactName
    contact: ContactName
    initial_password: Annotated[str, StringConstraints(min_length=12, max_length=128)]
    role_ids: list[UuidValue] = Field(default_factory=list)


class AccountUpdate(RequestModel):
    version: Annotated[int, Field(ge=1)]
    display_name: ContactName
    contact: ContactName


class AccountStatusChange(RequestModel):
    version: Annotated[int, Field(ge=1)]
    status: AccountStatus
    reason: Reason


class AccountRoleBindingInput(RequestModel):
    role_id: UuidValue
    tenant_id: UuidValue | None = None
    scope_type: Literal["tenant", "organization", "store", "department"] = "tenant"
    organization_id: UuidValue | None = None
    store_id: UuidValue | None = None
    department_id: UuidValue | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        if self.tenant_id is None and self.scope_type != "tenant":
            raise ValueError("全局平台角色不能配置租户内范围")
        if self.tenant_id is None and any((self.organization_id, self.store_id, self.department_id)):
            raise ValueError("全局平台角色不能携带租户范围")
        _validate_scope(self.scope_type, self.organization_id, self.store_id, self.department_id)
        return self


class AccountBindingsReplace(RequestModel):
    version: Annotated[int, Field(ge=1)]
    bindings: list[AccountRoleBindingInput]
    reason: Reason


class Role(ApiModel):
    id: UUID
    code: str
    name: str
    description: str
    surface: NormalizedSurface
    tenant_id: UUID | None
    tenant_name: str | None
    status: RoleStatus
    version: int
    action_codes: list[str]
    affected_member_count: int
    built_in: bool


class RolePermissions(ApiModel):
    can_create: bool
    can_edit: bool
    can_disable: bool
    can_preview: bool


class RoleList(ApiModel):
    items: list[Role]
    total: int
    page: int
    page_size: int
    permissions: RolePermissions


class RoleWriteInput(RequestModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    name: DisplayName
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = ""
    surface: NormalizedSurface
    tenant_id: UuidValue | None = None
    action_codes: ActionCodes
    version: Annotated[int, Field(ge=0)]
    preview_token: str | None = None

    @model_validator(mode="after")
    def validate_surface(self):
        if self.surface == "platform" and self.tenant_id is not None:
            raise ValueError("平台角色不能指定租户")
        if self.surface != "platform" and self.tenant_id is None:
            raise ValueError("租户角色必须指定租户")
        return self


class RolePreviewRequest(RequestModel):
    role_id: UuidValue | None = None
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    name: DisplayName
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = ""
    surface: NormalizedSurface
    tenant_id: UuidValue | None = None
    action_codes: ActionCodes
    version: Annotated[int, Field(ge=0)] = 0

    @model_validator(mode="after")
    def validate_surface(self):
        if self.surface == "platform" and self.tenant_id is not None:
            raise ValueError("平台角色不能指定租户")
        if self.surface != "platform" and self.tenant_id is None:
            raise ValueError("租户角色必须指定租户")
        return self


class RolePreview(ApiModel):
    preview_token: str
    expires_at: datetime
    role_version: int
    next_version: int
    affected_member_count: int
    added_actions: list[PermissionAction]
    removed_actions: list[PermissionAction]
    added_high_risk_actions: list[PermissionAction]


class RoleStatusChange(RequestModel):
    version: Annotated[int, Field(ge=1)]
    status: RoleStatus
    reason: Reason


class RoleVersion(ApiModel):
    role_id: UUID
    version: int
    surface: RoleSurface
    code: str
    name: str
    description: str
    status: RoleStatus
    action_codes: list[str]
    created_at: datetime


class RoleVersionList(ApiModel):
    items: list[RoleVersion]


class RoleMember(ApiModel):
    id: UUID
    member_id: UUID | None = None
    account_id: UUID | None = None
    subject_type: Literal["platform_account", "tenant_member"]
    username: str
    display_name: str
    status: str
    auth_epoch: int
    role_version: int


class RoleMemberList(ApiModel):
    items: list[RoleMember]


class GrantScopeInput(RequestModel):
    scope_type: Literal["tenant", "organization", "store", "department"] = "organization"
    organization_id: UuidValue | None = None
    store_id: UuidValue | None = None
    department_id: UuidValue | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        _validate_scope(self.scope_type, self.organization_id, self.store_id, self.department_id)
        return self


class GrantDraft(GrantScopeInput):
    role_id: UuidValue
    starts_at: DateTimeValue
    ends_at: DateTimeValue
    basis: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

    @model_validator(mode="after")
    def validate_period(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("授权结束时间必须晚于开始时间")
        return self


class GrantAppendRequest(GrantDraft):
    grant_revision: Annotated[int, Field(ge=0)]


class GrantReplaceRequest(RequestModel):
    grant_revision: Annotated[int, Field(ge=0)]
    basis: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    grants: list[GrantDraft] = Field(min_length=1)


class GrantRevokeRequest(RequestModel):
    grant_revision: Annotated[int, Field(ge=0)]
    reason: Reason


class MemberGrant(ApiModel):
    id: UUID
    member_id: UUID
    role: RoleSummary
    scope_type: Literal["tenant", "organization", "store", "department"]
    organization_id: UUID | None
    store_id: UUID | None
    department_id: UUID | None
    starts_at: datetime
    ends_at: datetime
    basis: str
    status: GrantStatus
    revoke_reason: str | None
    version: int


class GrantPermissions(ApiModel):
    can_append: bool
    can_replace: bool
    can_revoke: bool
    can_check_effective: bool


class GrantBundle(ApiModel):
    member_id: UUID
    grant_revision: int
    grants: list[MemberGrant]
    permissions: GrantPermissions


class EffectivePermissionCheckInput(RequestModel):
    tenant_id: UuidValue | None = None
    target_type: Literal["tenant", "organization", "store", "department"] | None = None
    target_id: UuidValue | None = None
    member_id: UuidValue | None = None
    subject_type: Literal["platform_account", "tenant_member"] = "tenant_member"
    subject_id: UuidValue | None = None
    action_code: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    scope_type: Literal["tenant", "organization", "store", "department"] = "tenant"
    organization_id: UuidValue | None = None
    store_id: UuidValue | None = None
    department_id: UuidValue | None = None
    at: DateTimeValue | None = None

    @model_validator(mode="after")
    def validate_subject_and_scope(self):
        if self.member_id is None and self.subject_id is None:
            raise ValueError("必须指定权限主体")
        _validate_scope(self.scope_type, self.organization_id, self.store_id, self.department_id)
        return self


class EffectiveRoleVersion(ApiModel):
    role_id: UUID
    role_name: str
    version: int


class EffectiveScopeChain(ApiModel):
    valid: bool
    message: str


class EffectivePermissionCheck(ApiModel):
    allowed: bool
    reasons: list[str]
    denied_reasons: list[str]
    role_versions: list[EffectiveRoleVersion]
    auth_epoch: int
    scope_chain: EffectiveScopeChain


def _validate_scope(
    scope_type: str, organization_id: UUID | None, store_id: UUID | None, department_id: UUID | None,
) -> None:
    if scope_type == "tenant" and any((organization_id, store_id, department_id)):
        raise ValueError("租户级范围不能携带机构、门店或部门")
    if scope_type == "organization" and (organization_id is None or store_id or department_id):
        raise ValueError("机构范围必须且只能指定机构")
    if scope_type == "store" and (organization_id is None or store_id is None or department_id):
        raise ValueError("门店范围必须指定机构和门店")
    if scope_type == "department" and (
        organization_id is None or store_id is None or department_id is None
    ):
        raise ValueError("部门范围必须指定机构、门店和部门")