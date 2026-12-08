import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from app.database import Database
from app.database.auth import AuthRepository
from app.database.reauth import ReauthRepository
from app.database.security_policies import SecurityPolicyRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.security import (
    ReauthChallenge,
    ReauthChallengeCreate,
    ReauthVerifyRequest,
    ReauthVerifyResponse,
)
from app.services.access import AccessError, now_utc, record_failure, utc
from app.services.auth import AuthError, AuthService, PASSWORDS
from app.services.tenant_auth import TenantAuthService
from argon2.exceptions import InvalidHashError, VerificationError


@dataclass(frozen=True)
class ReauthIdentity:
    actor_type: str
    account_id: str | None
    member_id: str | None
    tenant_id: str | None
    session_id: str
    auth_epoch: int
    policy_version: int
    password_hash: str
    display_name: str


class ReauthService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def create_challenge(
        self, data: ReauthChallengeCreate, platform_token: str | None, tenant_token: str | None,
        request_id: str,
    ) -> ReauthChallenge:
        identity: ReauthIdentity | None = None
        try:
            with self._database.transaction() as connection:
                identity = self._identity(
                    connection, data.surface, platform_token, tenant_token,
                )
                policy = self._policy(connection, identity)
                now = now_utc()
                values = {
                    "id": str(uuid4()), "actor_type": identity.actor_type,
                    "actor_account_id": identity.account_id, "actor_member_id": identity.member_id,
                    "tenant_id": identity.tenant_id, "session_id": identity.session_id,
                    "auth_epoch": identity.auth_epoch, "policy_version": policy.version,
                    "action": data.action, "resource_type": data.resource_type,
                    "resource_id": data.resource_id, "resource_version": data.resource_version,
                    "max_attempts": policy.reauth_max_attempts,
                    "expires_at": now + timedelta(seconds=policy.reauth_ttl_seconds),
                    "created_at": now,
                }
                repository = ReauthRepository(connection)
                repository.create_challenge(values)
                self._audit(
                    connection, identity, request_id, "auth.reauth.challenge", values["id"],
                    "success", now, reason="CHALLENGE_CREATED",
                )
                return ReauthChallenge(
                    id=values["id"], status="pending", action=data.action,
                    resource_type=data.resource_type, resource_id=data.resource_id,
                    resource_version=data.resource_version, expires_at=utc(values["expires_at"]),
                    proof_expires_at=None,
                )
        except (AccessError, AuthError) as error:
            record_failure(
                self._database, request_id=request_id, action="auth.reauth.challenge",
                target_type="reauth_challenge", target_id=data.resource_id,
                outcome="denied", reason=error.code,
                tenant_id=identity.tenant_id if identity else None,
                actor_member_id=identity.member_id if identity else None,
                actor_account_id=identity.account_id if identity else None,
            )
            raise

    def challenge(
        self, challenge_id: str, surface: str | None, platform_token: str | None,
        tenant_token: str | None,
    ) -> ReauthChallenge:
        with self._database.transaction() as connection:
            row = ReauthRepository(connection).challenge(challenge_id)
            if row is None:
                raise _not_found()
            identity = self._identity(
                connection, surface or row["actor_type"], platform_token, tenant_token,
            )
            self._ensure_owner(row, identity)
            status = row["status"]
            if status == "pending" and row["expires_at"] <= now_utc():
                status = "expired"
            return _challenge_view(row, status)

    def verify(
        self, data: ReauthVerifyRequest, platform_token: str | None, tenant_token: str | None,
        request_id: str,
    ) -> ReauthVerifyResponse:
        identity: ReauthIdentity | None = None
        failure: AccessError | None = None
        try:
            with self._database.transaction() as connection:
                repository = ReauthRepository(connection)
                row = repository.challenge(str(data.challenge_id), for_update=True)
                if row is None:
                    raise _not_found()
                identity = self._identity(
                    connection, row["actor_type"], platform_token, tenant_token,
                )
                self._ensure_owner(row, identity)
                now = now_utc()
                if row["expires_at"] <= now or row["status"] == "expired":
                    repository.mark_attempt(row["id"], row["attempts"], True, now)
                    failure = AccessError(
                        410, "REAUTH_CHALLENGE_EXPIRED", "复核挑战已过期",
                    )
                elif row["status"] != "pending":
                    failure = AccessError(
                        409, "REAUTH_CHALLENGE_USED", "复核挑战不可重复使用",
                    )
                elif not _verify(row_password := identity.password_hash, data.password):
                    attempts = int(row["attempts"]) + 1
                    repository.mark_attempt(
                        row["id"], attempts, attempts >= int(row["max_attempts"]), now,
                    )
                    failure = AccessError(
                        401, "REAUTH_INVALID_CREDENTIALS", "复核密码错误",
                    )
                else:
                    policy = self._policy(connection, identity)
                    if row["policy_version"] != policy.version:
                        failure = AccessError(
                            409, "REAUTH_PROOF_STALE", "安全策略已变化，请重新发起复核",
                        )
                    else:
                        proof = secrets.token_urlsafe(32)
                        proof_expires_at = now + timedelta(seconds=policy.reauth_ttl_seconds)
                        repository.mark_verified(
                            row["id"], _digest(proof), now, proof_expires_at,
                        )
                        self._audit(
                            connection, identity, request_id, "auth.reauth.verify", row["id"],
                            "success", now, reason="REAUTH_VERIFIED",
                        )
                        return ReauthVerifyResponse(
                            proof=proof, expires_at=utc(proof_expires_at),
                        )
        except (AccessError, AuthError) as error:
            if identity is not None:
                self._record_verify_failure(identity, request_id, str(data.challenge_id), error.code)
            else:
                record_failure(
                    self._database, request_id=request_id, action="auth.reauth.verify",
                    target_type="reauth_challenge", target_id=str(data.challenge_id),
                    outcome="denied", reason=error.code,
                )
            raise
        if failure is not None:
            assert identity is not None
            self._record_verify_failure(
                identity, request_id, str(data.challenge_id), failure.code,
            )
            raise failure
        raise AccessError(409, "REAUTH_PROOF_INVALID", "复核证明无效")

    def _record_verify_failure(
        self, identity: ReauthIdentity, request_id: str, challenge_id: str, reason: str,
    ) -> None:
        record_failure(
            self._database, request_id=request_id, action="auth.reauth.verify",
            target_type="reauth_challenge", target_id=challenge_id, outcome="denied",
            reason=reason, tenant_id=identity.tenant_id,
            actor_member_id=identity.member_id, actor_account_id=identity.account_id,
        )

    def consume(
        self, connection, proof: str | None, *, actor_type: str,
        account_id: str | None, member_id: str | None, tenant_id: str | None,
        session_id: str, auth_epoch: int, action: str, resource_type: str,
        resource_id: str, resource_version: int | None,
        request_method: str, request_path: str,
    ) -> None:
        if not proof:
            raise AccessError(
                428, "REAUTH_REQUIRED", "该操作需要重新验证密码",
                details={
                    "reauth": {
                        "actionCode": action,
                        "resourceType": resource_type,
                        "resourceId": resource_id,
                        "resourceVersion": resource_version,
                        "surface": actor_type,
                        "method": request_method.upper(),
                        "path": request_path,
                    },
                },
            )
        repository = ReauthRepository(connection)
        row = repository.challenge_by_proof(_digest(proof))
        if row is None:
            raise AccessError(409, "REAUTH_PROOF_INVALID", "复核证明无效")
        if row["status"] == "used":
            raise AccessError(409, "REAUTH_PROOF_USED", "复核证明已使用")
        if row["status"] != "verified" or row["proof_expires_at"] is None:
            raise AccessError(409, "REAUTH_PROOF_INVALID", "复核证明无效")
        if row["proof_expires_at"] <= now_utc():
            raise AccessError(410, "REAUTH_PROOF_EXPIRED", "复核证明已过期")
        if (
            row["actor_type"] != actor_type
            or row["actor_account_id"] != account_id
            or row["actor_member_id"] != member_id
            or (actor_type == "tenant" and row["tenant_id"] != tenant_id)
            or row["session_id"] != session_id
            or row["auth_epoch"] != auth_epoch
            or row["action"] != action
            or row["resource_type"] != resource_type
            or row["resource_id"] != resource_id
            or row["resource_version"] != resource_version
        ):
            raise AccessError(409, "REAUTH_PROOF_INVALID", "复核证明与当前操作不匹配")
        current_policy = self._policy_version(connection, actor_type, tenant_id)
        if row["policy_version"] != current_policy:
            raise AccessError(409, "REAUTH_PROOF_STALE", "安全策略已变化，请重新复核")
        repository.mark_used(row["id"], now_utc())

    def policy_version(self, connection, actor_type: str, tenant_id: str | None) -> int:
        return self._policy_version(connection, actor_type, tenant_id)

    def _identity(
        self, connection, surface: str | None, platform_token: str | None, tenant_token: str | None,
    ) -> ReauthIdentity:
        if surface is None:
            if platform_token and tenant_token:
                raise AccessError(409, "REAUTH_SURFACE_REQUIRED", "请明确复核身份类型")
            surface = "platform" if platform_token else "tenant"
        if surface == "platform":
            if not platform_token:
                raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
            account, session_id, _ = AuthService.require_session(AuthRepository(connection), platform_token)
            policy = SecurityPolicyRepository(connection).platform_policy()
            password_hash = ReauthRepository(connection).platform_password_hash(account["id"])
            if password_hash is None:
                raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
            return ReauthIdentity(
                "platform", account["id"], None, None, session_id,
                int(account["auth_epoch"]), policy.version, password_hash, account["display_name"],
            )
        if not tenant_token:
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        context = TenantAuthService.require_session(TenantAuthRepository(connection), tenant_token)
        member = TenantAuthRepository(connection).find_session_member(
            context.tenant_id, context.member_id,
        )
        policy = SecurityPolicyRepository(connection).tenant_policy(context.tenant_id)
        password_hash = ReauthRepository(connection).tenant_password_hash(
            context.tenant_id, context.member_id,
        )
        if member is None or password_hash is None:
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        return ReauthIdentity(
            "tenant", None, context.member_id, context.tenant_id, context.session_id or "",
            int(member["auth_epoch"]), policy.version, password_hash, context.display_name,
        )

    def _policy(self, connection, identity: ReauthIdentity):
        policies = SecurityPolicyRepository(connection)
        return (
            policies.platform_policy() if identity.actor_type == "platform"
            else policies.tenant_policy(str(identity.tenant_id))
        )

    def _policy_version(self, connection, actor_type: str, tenant_id: str | None) -> int:
        policies = SecurityPolicyRepository(connection)
        return (
            policies.platform_policy().version if actor_type == "platform"
            else policies.tenant_policy(str(tenant_id)).version
        )

    @staticmethod
    def _ensure_owner(row: dict, identity: ReauthIdentity) -> None:
        if (
            row["actor_type"] != identity.actor_type
            or row["actor_account_id"] != identity.account_id
            or row["actor_member_id"] != identity.member_id
            or row["tenant_id"] != identity.tenant_id
            or row["session_id"] != identity.session_id
            or row["auth_epoch"] != identity.auth_epoch
        ):
            raise _not_found()

    @staticmethod
    def _audit(
        connection, identity: ReauthIdentity, request_id: str, action: str,
        target_id: str, outcome: str, now: datetime, reason: str | None = None,
    ) -> None:
        TenantAuthRepository(connection).audit(
            request_id, identity.actor_type, identity.member_id, identity.account_id,
            identity.tenant_id, action, "reauth_challenge", target_id, outcome, now,
            reason=reason,
        )


def _challenge_view(row: dict, status: str) -> ReauthChallenge:
    return ReauthChallenge(
        id=row["id"], status=status, action=row["action"], resource_type=row["resource_type"],
        resource_id=row["resource_id"], resource_version=row["resource_version"],
        expires_at=utc(row["expires_at"]), proof_expires_at=utc(row["proof_expires_at"]),
    )


def _verify(password_hash: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return False


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
