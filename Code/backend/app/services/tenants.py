import json
import logging
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import pymysql

from app.database import Database
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.security_policies import SecurityPolicyRepository
from app.database.tenants import TenantRepository
from app.models.tenants import (
    CapabilitiesResponse,
    Department,
    Invitation,
    Member,
    OnboardingRequest,
    OnboardingResult,
    Organization,
    Store,
    Tenant,
    TenantDetail,
    TenantList,
    TenantPermissions,
    TenantResponse,
    TenantStatusRequest,
    TenantUpdateRequest,
)
from app.services.auth import AuthService
from app.services.tenancy_rules import (
    PLATFORM_ONBOARD,
    PLATFORM_READ,
    PLATFORM_STATUS,
    PLATFORM_TENANT_MEMBER_READ,
    PLATFORM_UPDATE,
    TENANT_ADMIN_ACTIONS,
    can_transition,
    canonical_request_digest,
    normalize_code,
    normalize_identifier,
    normalize_username,
    normalized_onboarding_payload,
)

logger = logging.getLogger(__name__)


class TenantError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class TenantService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def _record_failure(
        self, *, request_id: str, actor_account_id: str | None, tenant_id: str | None,
        action: str, target_type: str, target_id: str, outcome: str, reason: str,
        before: dict[str, Any] | None = None, after: dict[str, Any] | None = None,
    ) -> None:
        if actor_account_id is None:
            return
        try:
            with self._database.transaction() as connection:
                TenantRepository(connection).audit(
                    request_id, actor_account_id, tenant_id, action, target_type, target_id,
                    outcome, _now(), reason=_reason(reason), before=before, after=after,
                )
        except Exception as audit_error:
            logger.warning(
                "failure_audit_write_failed %s",
                json.dumps({
                    "event": "failure_audit_write_failed",
                    "requestId": request_id,
                    "action": action,
                    "targetType": target_type,
                    "outcome": outcome,
                    "reasonCode": reason.split(":", 1)[0][:64],
                    "actorType": "platform" if actor_account_id else "system",
                    "tenantPresent": tenant_id is not None,
                    "errorType": type(audit_error).__name__,
                }, ensure_ascii=False, separators=(",", ":")),
            )
            return

    def capabilities(self, token: str | None) -> CapabilitiesResponse:
        with self._database.transaction() as connection:
            account, _, now = AuthService.require_session(AuthRepository(connection), token)
            allowed = PermissionRepository(connection).has_global_action(
                account["id"], PLATFORM_ONBOARD, now,
            )
            return CapabilitiesResponse(can_onboard_tenants=allowed)

    def list_tenants(
        self, token: str | None, query: str, status: str | None, page: int, page_size: int,
    ) -> TenantList:
        with self._database.transaction() as connection:
            account, _, now = AuthService.require_session(AuthRepository(connection), token)
            rows, total = TenantRepository(connection).list_tenants(
                account["id"], now, query.strip(), status, page, page_size,
            )
            return TenantList(
                items=[_tenant(row) for row in rows], total=total, page=page, page_size=page_size,
            )

    def detail(self, token: str | None, tenant_id: str) -> TenantDetail:
        with self._database.transaction() as connection:
            account, _, now = AuthService.require_session(AuthRepository(connection), token)
            repo = TenantRepository(connection)
            row = repo.find_tenant(tenant_id)
            actions = PermissionRepository(connection).tenant_actions(account["id"], tenant_id, now)
            if row is None or PLATFORM_READ not in actions:
                raise _not_found()
            can_read_members = PLATFORM_TENANT_MEMBER_READ in actions
            members = []
            if can_read_members:
                for item in repo.list_members(tenant_id):
                    invitation = None
                    if item["invitation_id"] is not None:
                        invitation = Invitation(
                            id=item["invitation_id"],
                            status=item["invitation_status"],
                            expires_at=_utc(item["invitation_expires_at"]),
                        )
                    members.append(Member(
                        id=item["id"], username=item["username"], display_name=item["display_name"],
                        contact=item["contact"], status=item["status"], invitation=invitation,
                    ))
            return TenantDetail(
                tenant=_tenant(row),
                organizations=[Organization(**item) for item in repo.list_organizations(tenant_id)],
                stores=[Store(**item) for item in repo.list_stores(tenant_id)],
                departments=[Department(**item) for item in repo.list_departments(tenant_id)],
                members=members,
                permissions=TenantPermissions(
                    can_update=PLATFORM_UPDATE in actions,
                    can_change_status=PLATFORM_STATUS in actions,
                    can_read_members=can_read_members,
                ),
            )

    def onboard(
        self, token: str | None, idempotency_key: UUID, request_id: str,
        data: OnboardingRequest,
    ) -> tuple[OnboardingResult, bool]:
        digest = canonical_request_digest(data)
        actor_id = None
        normalized_tenant_code = normalize_code(data.tenant.code)
        try:
            with self._database.transaction() as connection:
                account, _, now = AuthService.require_session(AuthRepository(connection), token)
                actor_id = account["id"]
                permissions = PermissionRepository(connection)
                if not permissions.has_global_action(account["id"], PLATFORM_ONBOARD, now):
                    raise TenantError(403, "FORBIDDEN", "当前账号无权开通租户")
                repo = TenantRepository(connection)
                record = repo.begin_idempotency(
                    str(uuid4()), account["id"], str(idempotency_key), "tenant.onboard", digest, now,
                )
                if record["status"] == "completed":
                    if record["operation"] != "tenant.onboard" or record["request_digest"] != digest:
                        raise TenantError(409, "IDEMPOTENCY_CONFLICT", "幂等键已用于不同的开通请求")
                    return OnboardingResult.model_validate(_json_value(record["response_body"])), True
                if record["request_digest"] != digest:
                    raise TenantError(409, "IDEMPOTENCY_CONFLICT", "幂等键已用于不同的开通请求")
                if record["status"] != "processing":
                    raise TenantError(409, "IDEMPOTENCY_CONFLICT", "该幂等请求仍在处理中")

                payload = normalized_onboarding_payload(data)
                tenant_id, member_id, invitation_id = str(uuid4()), str(uuid4()), str(uuid4())
                organization_id, store_id, department_id = str(uuid4()), str(uuid4()), str(uuid4())
                role_id, grant_id, binding_id = str(uuid4()), str(uuid4()), str(uuid4())
                tenant = payload["tenant"]
                organization = payload["organization"]
                store = payload["store"]
                department = payload["department"]
                administrator = payload["administrator"]
                department_store_id = store_id if department["scope"] == "store" else None

                repo.create_tenant(
                    tenant_id, tenant["code"], normalize_code(tenant["code"]), tenant["name"],
                    tenant["legalName"], tenant["subjectIdentifier"],
                    normalize_identifier(tenant["subjectIdentifier"]), tenant["contactName"],
                    tenant["contactPhone"], data.tenant.valid_from, data.tenant.valid_until,
                    account["id"], now,
                )
                SecurityPolicyRepository(connection).ensure_tenant_policy(tenant_id, account["id"], now)
                repo.create_organization(
                    organization_id, tenant_id, organization["code"],
                    normalize_code(organization["code"]), organization["name"], now,
                )
                repo.create_store(
                    store_id, tenant_id, organization_id, store["code"],
                    normalize_code(store["code"]), store["name"], store["address"],
                    store["confirmedBy"], now,
                )
                repo.create_department(
                    department_id, tenant_id, organization_id, department_store_id,
                    department["code"], normalize_code(department["code"]), department["name"],
                    department["scope"], now,
                )
                repo.create_member(
                    member_id, tenant_id, normalize_username(administrator["username"]),
                    administrator["displayName"], administrator["contact"], now,
                )
                repo.create_tenant_admin_role(role_id, tenant_id, TENANT_ADMIN_ACTIONS, now)
                valid_until = max(
                    datetime.combine(data.tenant.valid_until, time.max), now + timedelta(seconds=1),
                )
                repo.create_member_grant(
                    grant_id, tenant_id, member_id, role_id, organization_id,
                    valid_until, account["id"], now,
                )
                repo.create_invitation(invitation_id, tenant_id, member_id, now + timedelta(days=7), now)
                permissions.assign_role(
                    binding_id, account["id"], "platform_operator", tenant_id, now, account["id"],
                )
                after = {
                    "tenantId": tenant_id, "status": "pending", "organizationId": organization_id,
                    "storeId": store_id, "departmentId": department_id, "memberId": member_id,
                    "invitationId": invitation_id, "invitationStatus": "pending_delivery",
                }
                repo.audit(
                    request_id, account["id"], tenant_id, "tenant.onboard", "tenant", tenant_id,
                    "success", now, after=after,
                )
                repo.audit(
                    request_id, account["id"], tenant_id, "tenant.invitation.create",
                    "tenant_invitation", invitation_id, "success", now, after=after,
                )
                result = OnboardingResult(
                    tenant_id=tenant_id, member_id=member_id, invitation_id=invitation_id,
                )
                repo.complete_idempotency(
                    record["id"], 201, result.model_dump(mode="json", by_alias=True), now,
                )
                return result, False
        except TenantError as error:
            if error.code == "FORBIDDEN":
                outcome, target_type, target_id = "denied", "tenant_code", normalized_tenant_code
            else:
                outcome, target_type, target_id = "conflict", "idempotency_key", str(idempotency_key)
            self._record_failure(
                request_id=request_id, actor_account_id=actor_id, tenant_id=None,
                action="tenant.onboard", target_type=target_type, target_id=target_id,
                outcome=outcome, reason=error.code,
            )
            raise
        except pymysql.err.IntegrityError as error:
            if error.args[0] == 1062:
                self._record_failure(
                    request_id=request_id, actor_account_id=actor_id, tenant_id=None,
                    action="tenant.onboard", target_type="tenant_code", target_id=normalized_tenant_code,
                    outcome="failed", reason="TENANT_CONFLICT",
                )
                raise TenantError(409, "TENANT_CONFLICT", "租户编码或主体标识已存在") from None
            raise

    def update(
        self, token: str | None, tenant_id: str, request_id: str, data: TenantUpdateRequest,
    ) -> TenantResponse:
        actor_id = None
        before = None
        try:
            with self._database.transaction() as connection:
                account, _, now = AuthService.require_session(AuthRepository(connection), token)
                actor_id = account["id"]
                repo = TenantRepository(connection)
                row = repo.find_tenant(tenant_id, for_update=True)
                actions = PermissionRepository(connection).tenant_actions(account["id"], tenant_id, now)
                if row is None or PLATFORM_UPDATE not in actions:
                    raise _not_found()
                before = _tenant_data(row)
                if row["version"] != data.version:
                    raise TenantError(409, "VERSION_CONFLICT", "租户资料已被更新，请刷新后重试")
                values = data.model_dump(mode="python")
                normalized_subject = normalize_identifier(values["subject_identifier"])
                repo.update_tenant(
                    tenant_id,
                    {
                        "legal_name": values["legal_name"],
                        "subject_identifier": values["subject_identifier"],
                        "normalized_subject_identifier": normalized_subject,
                        "contact_name": values["contact_name"],
                        "contact_phone": values["contact_phone"],
                        "valid_from": values["valid_from"],
                        "valid_until": values["valid_until"],
                    },
                    now,
                )
                updated = repo.find_tenant(tenant_id)
                repo.audit(
                    request_id, account["id"], tenant_id, "tenant.update", "tenant", tenant_id,
                    "success", now, before=before, after=_tenant_data(updated),
                )
                return TenantResponse(tenant=_tenant(updated))
        except TenantError as error:
            if error.code == "TENANT_NOT_FOUND":
                outcome = "denied"
                audit_tenant_id = None
                reason = "TENANT_NOT_FOUND"
            else:
                outcome = "conflict"
                audit_tenant_id = tenant_id
                reason = _version_reason(data.version, before["version"] if before else None)
            self._record_failure(
                request_id=request_id, actor_account_id=actor_id, tenant_id=audit_tenant_id,
                action="tenant.update", target_type="tenant", target_id=tenant_id,
                outcome=outcome, reason=reason, before=before,
            )
            raise
        except pymysql.err.IntegrityError as error:
            if error.args[0] == 1062:
                self._record_failure(
                    request_id=request_id, actor_account_id=actor_id, tenant_id=tenant_id,
                    action="tenant.update", target_type="tenant", target_id=tenant_id,
                    outcome="failed", reason="TENANT_CONFLICT", before=before,
                )
                raise TenantError(409, "TENANT_CONFLICT", "租户主体标识已存在") from None
            raise

    def change_status(
        self, token: str | None, tenant_id: str, request_id: str, data: TenantStatusRequest,
    ) -> TenantResponse:
        actor_id = None
        before = None
        try:
            with self._database.transaction() as connection:
                account, _, now = AuthService.require_session(AuthRepository(connection), token)
                actor_id = account["id"]
                repo = TenantRepository(connection)
                row = repo.find_tenant(tenant_id, for_update=True)
                actions = PermissionRepository(connection).tenant_actions(account["id"], tenant_id, now)
                if row is None or PLATFORM_STATUS not in actions:
                    raise _not_found()
                before = _tenant_data(row)
                if row["version"] != data.version:
                    raise TenantError(409, "VERSION_CONFLICT", "租户资料已被更新，请刷新后重试")
                if not can_transition(row["status"], data.status):
                    raise TenantError(409, "INVALID_TRANSITION", "当前租户状态无法转换为目标状态")
                repo.update_status(tenant_id, data.status, now)
                updated = repo.find_tenant(tenant_id)
                repo.audit(
                    request_id, account["id"], tenant_id, "tenant.status.change", "tenant", tenant_id,
                    "success", now, reason=data.reason, before=before, after=_tenant_data(updated),
                )
                return TenantResponse(tenant=_tenant(updated))
        except TenantError as error:
            if error.code == "TENANT_NOT_FOUND":
                outcome = "denied"
                audit_tenant_id = None
                reason = "TENANT_NOT_FOUND"
            elif error.code == "VERSION_CONFLICT":
                outcome = "conflict"
                audit_tenant_id = tenant_id
                reason = _version_reason(data.version, before["version"] if before else None)
            else:
                outcome = "rejected"
                audit_tenant_id = tenant_id
                current = before["status"] if before else "unknown"
                reason = f"INVALID_TRANSITION:{current}->{data.status}:{data.reason}"
            self._record_failure(
                request_id=request_id, actor_account_id=actor_id, tenant_id=audit_tenant_id,
                action="tenant.status.change", target_type="tenant", target_id=tenant_id,
                outcome=outcome, reason=reason, before=before,
            )
            raise


def _tenant(row: dict) -> Tenant:
    return Tenant(
        id=row["id"], code=row["code"], name=row["name"], legal_name=row["legal_name"],
        subject_identifier=row["subject_identifier"], contact_name=row["contact_name"],
        contact_phone=row["contact_phone"], valid_from=row["valid_from"],
        valid_until=row["valid_until"], status=row["status"], version=row["version"],
    )


def _tenant_data(row: dict) -> dict[str, Any]:
    return _tenant(row).model_dump(mode="json", by_alias=True)


def _json_value(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _reason(value: str) -> str:
    return value[:500]


def _version_reason(expected: int, actual: int | None) -> str:
    return f"VERSION_CONFLICT:expected={expected},actual={actual}"


def _not_found() -> TenantError:
    return TenantError(404, "TENANT_NOT_FOUND", "租户不存在或当前账号无权查看")