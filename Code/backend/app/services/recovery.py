import hashlib
import secrets
from datetime import timedelta
from uuid import uuid4

from argon2.exceptions import InvalidHashError, VerificationError

from app.config import Settings
from app.database import Database
from app.database.security_policies import SecurityPolicyRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.security import (
    RecoveryCapabilities,
    RecoveryCompleteRequest,
    RecoveryRequestInput,
)
from app.services.access import AccessError, now_utc, record_failure
from app.services.auth import PASSWORDS
from app.services.recovery_outbox import RecoveryOutboxService
from app.services.tenancy_rules import normalize_code, normalize_username


RECOVERY_LIFETIME_SECONDS = 900


class RecoveryService:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._settings = settings
        self._outbox = RecoveryOutboxService(database, settings)

    def capabilities(self, tenant_code: str | None = None) -> RecoveryCapabilities:
        enabled = (
            self._settings.recovery_enabled
            and self._settings.recovery_provider == "manual"
            and self._settings.recovery_outbox_key is not None
            and self._settings.recovery_delivery_dir is not None
        )
        ttl = RECOVERY_LIFETIME_SECONDS
        if self._database is not None:
            with self._database.transaction() as connection:
                policies = SecurityPolicyRepository(connection)
                policy = (
                    policies.tenant_policy_for_code(normalize_code(tenant_code))
                    if tenant_code else policies.platform_policy()
                )
                ttl = policy.recovery_ttl_seconds
                enabled = enabled and policy.recovery_enabled
        return RecoveryCapabilities(
            enabled=enabled,
            provider="manual" if enabled else "disabled",
            token_ttl_seconds=ttl,
        )

    def request(self, data: RecoveryRequestInput, request_id: str) -> None:
        if (
            not self._settings.recovery_enabled
            or self._settings.recovery_provider != "manual"
            or self._settings.recovery_outbox_key is None
            or self._settings.recovery_delivery_dir is None
        ):
            raise AccessError(503, "RECOVERY_DISABLED", "密码找回功能未启用")
        now = now_utc()
        token = secrets.token_urlsafe(32)
        token_hash = _digest(token)
        request_key = str(uuid4())
        identity = None
        tenant_id = None
        policy_ttl = RECOVERY_LIFETIME_SECONDS
        with self._database.transaction() as connection:
            policies = SecurityPolicyRepository(connection)
            if data.scope == "tenant":
                if not data.tenant_code:
                    raise AccessError(422, "VALIDATION_ERROR", "租户找回必须提供租户编码")
                tenant_code = normalize_code(data.tenant_code)
                policy = policies.tenant_policy_for_code(tenant_code)
                policy_ttl = policy.recovery_ttl_seconds
                if not policy.recovery_enabled:
                    raise AccessError(503, "RECOVERY_DISABLED", "密码找回功能未启用")
                identity = self._tenant_identity(
                    connection, tenant_code, normalize_username(data.username),
                )
                tenant_id = identity["tenant_id"] if identity else None
            else:
                policy = policies.platform_policy()
                policy_ttl = policy.recovery_ttl_seconds
                if not policy.recovery_enabled:
                    raise AccessError(503, "RECOVERY_DISABLED", "密码找回功能未启用")
                identity = self._platform_identity(connection, data.username.lower())
            expires_at = now + timedelta(seconds=policy_ttl)
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO password_recovery_requests "
                    "(id, scope_kind, tenant_id, account_id, member_id, username_hash, token_hash, "
                    "status, expires_at, created_at) VALUES "
                    "(%s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)",
                    (request_key, data.scope, tenant_id,
                     identity.get("account_id") if identity else None,
                     identity.get("member_id") if identity else None,
                     _digest(f"{data.scope}:{data.tenant_code or ''}:{data.username.lower()}"),
                     token_hash, expires_at, now),
                )
                self._outbox.enqueue(connection, request_key, token, now)
                TenantAuthRepository(connection).audit(
                    request_id, "system", None, None, tenant_id,
                    "auth.recovery.request", "password_recovery", request_key,
                    "success", now, reason="RECOVERY_REQUEST_ACCEPTED",
                )
        try:
            self._outbox.attempt(request_key, request_id)
        except Exception:
            record_failure(
                self._database, request_id=request_id, action="auth.recovery.deliver",
                target_type="password_recovery", target_id=request_key,
                outcome="failed", reason="RECOVERY_DELIVERY_INTERNAL",
            )

    def retry_outbox(self, recovery_request_id: str, request_id: str) -> bool:
        return self._outbox.attempt(recovery_request_id, request_id)

    def complete(self, data: RecoveryCompleteRequest, request_id: str) -> None:
        try:
            self._complete(data, request_id)
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action="auth.recovery.complete",
                target_type="password_recovery", target_id=_digest(data.token).hex(),
                outcome="denied" if error.status in {401, 403, 404} else "rejected",
                reason=error.code,
            )
            raise

    def _complete(self, data: RecoveryCompleteRequest, request_id: str) -> None:
        if not _password_policy_valid(data.new_password):
            raise AccessError(
                422, "PASSWORD_POLICY",
                "密码需为12至128个字符，且包含大小写字母、数字、符号中的至少三类",
            )
        with self._database.transaction() as connection:
            row = self._one(
                connection,
                "SELECT id, scope_kind, tenant_id, account_id, member_id, status, expires_at "
                "FROM password_recovery_requests WHERE token_hash = %s FOR UPDATE",
                (_digest(data.token),),
            )
            if row is None:
                raise AccessError(404, "RECOVERY_TOKEN_INVALID", "找回凭据无效")
            now = now_utc()
            if row["status"] == "completed":
                raise AccessError(409, "RECOVERY_TOKEN_USED", "找回凭据已使用")
            if row["status"] == "revoked":
                raise AccessError(410, "RECOVERY_TOKEN_REVOKED", "找回凭据已撤销")
            if row["status"] == "expired" or row["expires_at"] <= now:
                raise AccessError(410, "RECOVERY_TOKEN_EXPIRED", "找回凭据已过期")
            password_hash = PASSWORDS.hash(data.new_password)
            if row["scope_kind"] == "platform":
                self._write(
                    connection,
                    "UPDATE platform_accounts SET password_hash = %s, auth_epoch = auth_epoch + 1 "
                    "WHERE id = %s",
                    (password_hash, row["account_id"]),
                )
                self._write(
                    connection,
                    "UPDATE platform_sessions SET revoked_at = %s "
                    "WHERE account_id = %s AND revoked_at IS NULL",
                    (now, row["account_id"]),
                )
            else:
                self._write(
                    connection,
                    "UPDATE tenant_members SET password_hash = %s, auth_epoch = auth_epoch + 1, "
                    "updated_at = %s WHERE tenant_id = %s AND id = %s",
                    (password_hash, now, row["tenant_id"], row["member_id"]),
                )
                self._write(
                    connection,
                    "UPDATE tenant_sessions SET revoked_at = %s WHERE tenant_id = %s "
                    "AND member_id = %s AND revoked_at IS NULL",
                    (now, row["tenant_id"], row["member_id"]),
                )
            self._write(
                connection,
                "UPDATE password_recovery_requests SET status = 'revoked', revoked_at = %s "
                "WHERE status = 'pending' AND id <> %s AND "
                "((scope_kind = 'platform' AND account_id = %s) OR "
                "(scope_kind = 'tenant' AND tenant_id = %s AND member_id = %s))",
                (now, row["id"], row["account_id"], row["tenant_id"], row["member_id"]),
            )
            self._write(
                connection,
                "UPDATE password_recovery_requests SET status = 'completed', completed_at = %s "
                "WHERE id = %s",
                (now, row["id"]),
            )
            TenantAuthRepository(connection).audit(
                request_id,
                "platform" if row["scope_kind"] == "platform" else "tenant",
                row["member_id"], row["account_id"], row["tenant_id"],
                "auth.recovery.complete", "password_recovery", row["id"],
                "success", now, reason="PASSWORD_RESET",
            )

    def _platform_identity(self, connection, username: str) -> dict | None:
        return self._one(
            connection,
            "SELECT id AS account_id FROM platform_accounts WHERE username = %s "
            "AND status = 'active'",
            (username,),
        )

    def _tenant_identity(self, connection, tenant_code: str, username: str) -> dict | None:
        return self._one(
            connection,
            "SELECT member.tenant_id, member.id AS member_id FROM tenants AS tenant "
            "JOIN tenant_members AS member ON member.tenant_id = tenant.id "
            "WHERE tenant.normalized_code = %s AND member.username = %s "
            "AND member.status = 'active' AND tenant.status IN ('trial', 'active')",
            (tenant_code, username),
        )

    @staticmethod
    def _one(connection, sql: str, parameters: tuple) -> dict | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    @staticmethod
    def _write(connection, sql: str, parameters: tuple) -> None:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)


def _password_policy_valid(password: str) -> bool:
    categories = sum((
        any(character.islower() for character in password),
        any(character.isupper() for character in password),
        any(character.isdigit() for character in password),
        any(not character.isalnum() for character in password),
    ))
    return 12 <= len(password) <= 128 and categories >= 3


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()
