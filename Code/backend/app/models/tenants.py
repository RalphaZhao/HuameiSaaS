from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

from app.models.auth import Username


TenantStatus = Literal["pending", "trial", "active", "restricted", "disabled", "exited"]
Code = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ContactName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
DateValue = Annotated[date, BeforeValidator(lambda value: date.fromisoformat(value) if isinstance(value, str) else value)]


def _camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ApiModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, alias_generator=_camel,
    )


class RequestModel(ApiModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, populate_by_name=True, alias_generator=_camel,
    )


class ServiceFields(RequestModel):
    legal_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    subject_identifier: Identifier
    contact_name: ContactName
    contact_phone: Phone
    valid_from: DateValue
    valid_until: DateValue

    @model_validator(mode="after")
    def validate_service_period(self):
        if self.valid_until < self.valid_from:
            raise ValueError("有效期结束日期不能早于开始日期")
        return self


class TenantOnboardingInput(ServiceFields):
    code: Code
    name: DisplayName


class OrganizationInput(RequestModel):
    code: Code
    name: DisplayName


class StoreInput(RequestModel):
    code: Code
    name: DisplayName
    address: Address
    confirmed_by: ContactName


class DepartmentInput(RequestModel):
    code: Code
    name: DisplayName
    scope: Literal["organization", "store"]


class AdministratorInput(RequestModel):
    username: Username
    display_name: ContactName
    contact: ContactName


class OnboardingRequest(RequestModel):
    tenant: TenantOnboardingInput
    organization: OrganizationInput
    store: StoreInput
    department: DepartmentInput
    administrator: AdministratorInput


class TenantUpdateRequest(ServiceFields):
    version: Annotated[int, Field(ge=1)]


class TenantStatusRequest(RequestModel):
    version: Annotated[int, Field(ge=1)]
    status: TenantStatus
    reason: Reason


class Tenant(ApiModel):
    id: UUID
    code: str
    name: str
    legal_name: str
    subject_identifier: str
    contact_name: str
    contact_phone: str
    valid_from: date
    valid_until: date
    status: TenantStatus
    version: int


class Organization(ApiModel):
    id: UUID
    code: str
    name: str
    status: str
    version: int


class Store(Organization):
    organization_id: UUID
    address: str
    confirmed_by: str


class Department(Organization):
    organization_id: UUID
    store_id: UUID | None
    scope: Literal["organization", "store"]


class Invitation(ApiModel):
    id: UUID
    status: str
    expires_at: datetime | None


class Member(ApiModel):
    id: UUID
    username: str
    display_name: str
    contact: str
    status: str
    invitation: Invitation | None


class TenantPermissions(ApiModel):
    can_update: bool
    can_change_status: bool
    can_read_members: bool


class TenantDetail(ApiModel):
    tenant: Tenant
    organizations: list[Organization]
    stores: list[Store]
    departments: list[Department]
    members: list[Member]
    permissions: TenantPermissions


class TenantList(ApiModel):
    items: list[Tenant]
    total: int
    page: int
    page_size: int


class OnboardingResult(ApiModel):
    tenant_id: UUID
    member_id: UUID
    invitation_id: UUID


class TenantResponse(ApiModel):
    tenant: Tenant


class CapabilitiesResponse(ApiModel):
    can_onboard_tenants: bool