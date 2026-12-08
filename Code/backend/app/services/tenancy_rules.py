import hashlib
import json
import unicodedata
from typing import Any

from app.models.tenants import OnboardingRequest


PLATFORM_ONBOARD = "platform.tenant.onboard"
PLATFORM_READ_ALL = "platform.tenant.read_all"
PLATFORM_READ = "platform.tenant.read"
PLATFORM_UPDATE = "platform.tenant.update"
PLATFORM_STATUS = "platform.tenant.status"
PLATFORM_TENANT_MEMBER_READ = "platform.tenant.member.read"
PLATFORM_OVERVIEW_READ = "platform.overview.read"
TENANT_WORKSPACE_READ = "tenant.workspace.read"
TENANT_OVERVIEW_READ = "tenant.overview.read"
TENANT_ORGANIZATION_READ = "tenant.organization.read"
TENANT_ORGANIZATION_CREATE = "tenant.organization.create"
TENANT_ORGANIZATION_MANAGE = "tenant.organization.manage"
TENANT_STORE_READ = "tenant.store.read"
TENANT_STORE_MANAGE = "tenant.store.manage"
TENANT_DEPARTMENT_READ = "tenant.department.read"
TENANT_DEPARTMENT_MANAGE = "tenant.department.manage"
TENANT_MEMBER_CREATE = "tenant.member.create"
TENANT_MEMBER_UPDATE = "tenant.member.update"
TENANT_MEMBER_STATUS = "tenant.member.status"
TENANT_MEMBER_SCOPE = "tenant.member.scope"
TENANT_MEMBER_INVITATION = "tenant.member.invitation"
TENANT_MEMBER_READ = "tenant.member.read"
ACCESS_ACTION_READ = "access.action.read"
ACCESS_ROLE_READ = "access.role.read"
ACCESS_ROLE_MANAGE = "access.role.manage"
ACCESS_EFFECTIVE_CHECK = "access.effective.check"
TENANT_MEMBER_GRANT_READ = "tenant.member.grant.read"
TENANT_MEMBER_GRANT_MANAGE = "tenant.member.grant.manage"
TENANT_SECURITY_POLICY_READ = "tenant.security.policy.read"
TENANT_SECURITY_POLICY_MANAGE = "tenant.security.policy.manage"
TENANT_SESSION_MANAGE = "tenant.session.manage"
TENANT_AUDIT_READ = "tenant.audit.read"
TENANT_AUDIT_EXPORT = "tenant.audit.export"
TENANT_RECOVERY_MANAGE = "tenant.recovery.manage"
TENANT_ADMIN_ACTIONS = (
    TENANT_MEMBER_READ,
    "tenant.member.manage",
    "tenant.role.read",
    "tenant.role.manage",
    "tenant.invitation.issue",
    TENANT_WORKSPACE_READ,
    TENANT_OVERVIEW_READ,
    TENANT_ORGANIZATION_READ,
    TENANT_ORGANIZATION_CREATE,
    TENANT_ORGANIZATION_MANAGE,
    TENANT_STORE_READ,
    TENANT_STORE_MANAGE,
    TENANT_DEPARTMENT_READ,
    TENANT_DEPARTMENT_MANAGE,
    TENANT_MEMBER_CREATE,
    TENANT_MEMBER_UPDATE,
    TENANT_MEMBER_STATUS,
    TENANT_MEMBER_SCOPE,
    TENANT_MEMBER_INVITATION,
    ACCESS_ACTION_READ,
    ACCESS_ROLE_READ,
    ACCESS_ROLE_MANAGE,
    ACCESS_EFFECTIVE_CHECK,
    TENANT_MEMBER_GRANT_READ,
    TENANT_MEMBER_GRANT_MANAGE,
    TENANT_SECURITY_POLICY_READ,
    TENANT_SECURITY_POLICY_MANAGE,
    TENANT_SESSION_MANAGE,
    TENANT_AUDIT_READ,
    TENANT_AUDIT_EXPORT,
    TENANT_RECOVERY_MANAGE,
)

TENANT_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"trial", "active", "disabled"}),
    "trial": frozenset({"active", "restricted", "disabled"}),
    "active": frozenset({"trial", "restricted", "disabled"}),
    "restricted": frozenset({"trial", "active", "disabled"}),
    "disabled": frozenset({"active", "exited"}),
    "exited": frozenset(),
}


def normalize_code(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().upper()


def normalize_identifier(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().upper()


def normalize_username(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().lower()


def normalized_onboarding_payload(data: OnboardingRequest) -> dict[str, Any]:
    payload = data.model_dump(mode="json", by_alias=True)
    payload["tenant"]["code"] = normalize_code(payload["tenant"]["code"])
    payload["tenant"]["subjectIdentifier"] = normalize_identifier(payload["tenant"]["subjectIdentifier"])
    payload["organization"]["code"] = normalize_code(payload["organization"]["code"])
    payload["store"]["code"] = normalize_code(payload["store"]["code"])
    payload["department"]["code"] = normalize_code(payload["department"]["code"])
    payload["administrator"]["username"] = normalize_username(payload["administrator"]["username"])
    return payload


def canonical_request_digest(data: OnboardingRequest) -> bytes:
    encoded = json.dumps(
        normalized_onboarding_payload(data),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).digest()


def can_transition(current: str, target: str) -> bool:
    return target in TENANT_TRANSITIONS.get(current, frozenset())