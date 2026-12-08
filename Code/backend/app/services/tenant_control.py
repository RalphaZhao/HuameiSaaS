import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.database import Database
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.database.tenants import TenantRepository
from app.config import Settings
from app.services.access import INVITATION_LIFETIME, now_utc
from app.services.invitation_outbox import InvitationOutboxService
from app.services.tenancy_rules import normalize_code, normalize_username, normalize_identifier


class TenantControlService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def assign_platform_role(
        self, username: str, role_code: str, tenant_code: str | None = None,
    ) -> dict:
        account_name = normalize_username(username)
        with self._database.transaction() as connection:
            repository = PermissionRepository(connection)
            account = repository.lock_platform_account(account_name)
            if account is None or account["status"] != "active":
                raise ValueError("平台账号不存在或已停用")
            tenant_id = None
            normalized_tenant_code = None
            if tenant_code is not None:
                normalized_tenant_code = normalize_code(tenant_code)
                tenant = TenantRepository(connection).find_tenant_by_normalized_code(
                    normalized_tenant_code,
                )
                if tenant is None:
                    raise ValueError("租户不存在")
                tenant_id = tenant["id"]
            binding = repository.assign_role(
                str(uuid4()), account["id"], role_code, tenant_id,
                datetime.now(UTC).replace(tzinfo=None),
            )
            return {
                "accountId": account["id"],
                "username": account["username"],
                "role": binding["code"],
                "tenantId": tenant_id,
                "tenantCode": normalized_tenant_code,
                "bindingId": binding["binding_id"],
            }

    def export_invitation_token(self, settings: Settings, invitation_id: str) -> str:
        return InvitationOutboxService(self._database, settings).export_token(invitation_id)

    def assign_tenant_admin_scope(
        self, tenant_code: str, username: str, request_id: str | None = None,
    ) -> dict:
        now = now_utc()
        request_id = request_id or str(uuid4())
        with self._database.transaction() as connection:
            tenant = TenantRepository(connection).find_tenant_by_normalized_code(
                normalize_identifier(tenant_code),
            )
            if tenant is None:
                raise ValueError("租户不存在")
            repository = TenantOperationsRepository(connection)
            member = repository.find_member_by_username(
                tenant["id"], normalize_username(username), for_update=True,
            )
            if member is None:
                raise ValueError("成员不存在")
            grants = repository.active_admin_grants(tenant["id"], member["id"], now)
            if not grants:
                raise ValueError("成员没有有效的 tenant_admin 授权")
            role_id = str(grants[0]["role_id"])
            valid_from = min(grant["valid_from"] for grant in grants)
            valid_until = max(grant["valid_until"] for grant in grants)
            created = repository.insert_tenant_scope_grant(
                str(uuid4()), tenant["id"], member["id"], role_id,
                valid_from, valid_until, now,
            )
            TenantAuthRepository(connection).audit(
                request_id, "system", None, None, tenant["id"],
                "tenant.member.scope.backfill", "tenant_member", member["id"],
                "success" if created else "noop", now,
                reason="ASSIGN_TENANT_ADMIN_SCOPE",
            )
            return {
                "tenantId": tenant["id"],
                "memberId": member["id"],
                "tenantScopeAdded": created,
                "requestId": request_id,
            }

    def retry_invitation_delivery(
        self, settings: Settings, invitation_id: str, request_id: str,
    ) -> bool:
        with self._database.transaction() as connection:
            tenant_id = TenantOperationsRepository(connection).invitation_tenant_id(invitation_id)
        if tenant_id is None:
            raise ValueError("邀请不存在")
        delivered_at = InvitationOutboxService(self._database, settings).attempt(
            tenant_id, invitation_id, request_id, respect_backoff=True,
        )
        return delivered_at is not None

    def issue_invitation(
        self, invitation_id: str, delivery_note: str | None = None,
    ) -> tuple[dict, str]:
        now = datetime.now(UTC).replace(tzinfo=None)
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        expires_at = now + INVITATION_LIFETIME
        with self._database.transaction() as connection:
            repository = TenantRepository(connection)
            invitation = repository.lock_invitation(invitation_id)
            if invitation is None:
                raise ValueError("邀请不存在")
            if invitation["member_status"] != "invited":
                raise ValueError("成员不处于待激活状态")
            if invitation["status"] not in {"pending_delivery", "pending"}:
                raise ValueError("邀请当前状态不允许签发")
            if invitation["expires_at"] <= now:
                raise ValueError("邀请已过期，不能签发")
            repository.issue_invitation(
                invitation_id, token_hash, expires_at, now, delivery_note,
            )
            request_id = str(uuid4())
            repository.audit(
                request_id, None, invitation["tenant_id"], "tenant.invitation.issue",
                "tenant_invitation", invitation_id, "success", now,
                reason=delivery_note,
            )
            return {
                "requestId": request_id,
                "invitationId": invitation_id,
                "tenantId": invitation["tenant_id"],
                "tenantCode": invitation["tenant_code"],
                "tenantName": invitation["tenant_name"],
                "username": invitation["username"],
                "expiresAt": expires_at.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z"),
            }, token