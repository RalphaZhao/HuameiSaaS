from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints, model_validator

from app.models.tenants import ApiModel, RequestModel


UuidValue = Annotated[UUID, BeforeValidator(lambda value: UUID(value) if isinstance(value, str) else value)]
DateTimeValue = Annotated[datetime, BeforeValidator(lambda value: datetime.fromisoformat(value) if isinstance(value, str) else value)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]


class PolicyInput(RequestModel):
    idle_timeout_minutes: Annotated[int, Field(ge=5, le=1440)] = 30
    absolute_timeout_minutes: Annotated[int, Field(ge=5, le=10080)] = 480
    abnormal_threshold: Annotated[int, Field(ge=3, le=20)] = 5
    abnormal_window_minutes: Annotated[int, Field(ge=1, le=1440)] = 15
    lockout_minutes: Annotated[int, Field(ge=1, le=1440)] = 15
    admin_review_mode: Literal["off", "required"] = "off"
    reauth_method: Literal["password"] = "password"
    reauth_ttl_seconds: Annotated[int, Field(ge=60, le=900)] = 300
    recovery_ttl_seconds: Annotated[int, Field(ge=60, le=3600)] = 900
    reauth_max_attempts: Annotated[int, Field(ge=1, le=10)] = 5
    recovery_enabled: bool = True

    @model_validator(mode="after")
    def validate_timeouts(self):
        if self.absolute_timeout_minutes < self.idle_timeout_minutes:
            raise ValueError("绝对超时不能短于空闲超时")
        return self


class PolicyUpdate(PolicyInput):
    version: Annotated[int, Field(ge=1)]


class SecurityPolicy(ApiModel):
    id: UUID
    scope_kind: Literal["platform", "tenant"]
    tenant_id: UUID | None
    idle_timeout_minutes: int
    absolute_timeout_minutes: int
    abnormal_threshold: int
    abnormal_window_minutes: int
    lockout_minutes: int
    admin_review_mode: Literal["off", "required"]
    reauth_method: Literal["password"]
    reauth_ttl_seconds: int
    recovery_ttl_seconds: int
    reauth_max_attempts: int
    recovery_enabled: bool
    version: int
    updated_by: UUID | None
    updated_at: datetime


class PolicyPermissions(ApiModel):
    can_read: bool
    can_edit: bool


class SecurityPolicyResponse(ApiModel):
    policy: SecurityPolicy
    permissions: PolicyPermissions


class ReauthChallengeCreate(RequestModel):
    surface: Literal["platform", "tenant"] | None = None
    action: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    resource_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    resource_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    resource_version: Annotated[int, Field(ge=0)] | None = None


class ReauthChallenge(ApiModel):
    id: UUID
    status: Literal["pending", "verified", "used", "expired", "failed"]
    action: str
    resource_type: str
    resource_id: str
    resource_version: int | None
    expires_at: datetime
    proof_expires_at: datetime | None


class ReauthVerifyRequest(RequestModel):
    challenge_id: UuidValue
    password: Password


class ReauthVerifyResponse(ApiModel):
    proof: str
    expires_at: datetime


class RecoveryCapabilities(ApiModel):
    enabled: bool
    provider: Literal["manual", "disabled"]
    token_ttl_seconds: int


class RecoveryRequestInput(RequestModel):
    scope: Literal["platform", "tenant"] = "platform"
    tenant_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class RecoveryCompleteRequest(RequestModel):
    token: Annotated[str, StringConstraints(min_length=32, max_length=128)]
    new_password: Password


class AdminSession(ApiModel):
    id: UUID
    account_id: UUID | None = None
    member_id: UUID | None = None
    tenant_id: UUID | None = None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    user_agent: str | None
    current: bool = False


class AdminSessionList(ApiModel):
    items: list[AdminSession]


class AdminSessionRevoke(RequestModel):
    session_id: UuidValue | None = None
    reason: Reason


class RevokedCount(ApiModel):
    revoked_count: int


class AuditEventSummary(ApiModel):
    id: str
    request_id: str
    actor_type: str
    actor_account_id: UUID | None
    actor_member_id: UUID | None
    tenant_id: UUID | None
    action: str
    target_type: str
    target_id: str
    outcome: str
    reason: str | None
    snapshot_status: Literal["complete", "partial", "missing"]
    policy_version: int | None
    happened_at: datetime


class AuditEventDetail(AuditEventSummary):
    before_values: dict[str, object] | None
    after_values: dict[str, object] | None
    full_snapshot: dict[str, object] | None
    role_versions: list[int | dict[str, object]]
    authorization_snapshot: dict[str, object] | None


class AuditPermissions(ApiModel):
    can_read: bool
    can_export: bool


class AuditEventList(ApiModel):
    items: list[AuditEventSummary]
    total: int
    page: int
    page_size: int
    permissions: AuditPermissions


class ExportJob(ApiModel):
    id: UUID
    kind: Literal["member_directory", "audit_events"]
    status: Literal["pending", "ready", "downloaded", "revoked", "expired", "failed"]
    row_count: int
    download_count: int
    max_downloads: int
    sha256: str | None
    expires_at: datetime
    completed_at: datetime | None
    downloaded_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime

class ExportJobList(ApiModel):
    items: list[ExportJob]
    total: int
    page: int
    page_size: int


class ExportRevokeRequest(RequestModel):
    reason: Reason
