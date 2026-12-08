import hashlib
import math
import re
import secrets
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from argon2.exceptions import InvalidHashError, VerificationError

from app.database import Database
from app.database.security_policies import SecurityPolicyRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.access import (
    InvitationActivateRequest,
    InvitationVerifyRequest,
    InvitationVerifyResponse,
    TenantAccessResponse,
    TenantAccount,
    TenantContext,
    TenantLoginRequest,
    TenantSession,
    TenantSessionsResponse,
)
from app.services.access import (
    IDLE_TIMEOUT,
    LOGIN_LIMIT,
    LOGIN_WINDOW,
    SESSION_LIFETIME,
    AccessContext,
    AccessError,
    access_permissions,
    audit_success,
    now_utc,
    record_failure,
    utc,
    visible_scope_models,
)
from app.services.auth import PASSWORDS
from app.services.tenancy_rules import normalize_code, normalize_username


_TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_-]{43}")
_DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
_VALID_TENANT_STATUSES = {"trial", "active"}


class TenantAuthService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def login(
        self, data: TenantLoginRequest, user_agent: str | None, request_id: str,
    ) -> tuple[TenantAccessResponse, str, int]:
        tenant_code = normalize_code(data.tenant_code)
        username = normalize_username(data.username)
        login_key = _digest(f"{tenant_code}\0{username}")
        error: AccessError | None = None
        with self._database.transaction() as connection:
            repository = TenantAuthRepository(connection)
            policy = SecurityPolicyRepository(connection).tenant_policy_for_code(tenant_code)
            limit = repository.lock_login_limit(login_key, now_utc())
            now = now_utc()
            start_value = limit["window_started_at"]
            count = limit["failure_count"]
            locked_until = limit.get("locked_until")
            window = timedelta(minutes=policy.abnormal_window_minutes)
            if start_value + window <= now:
                start_value, count, locked_until = now, 0, None
            if locked_until is not None and locked_until > now:
                retry_after = max(1, math.ceil((locked_until - now).total_seconds()))
                error = AccessError(429, "TENANT_LOGIN_RATE_LIMITED", "尝试次数过多，请稍后再试", retry_after=retry_after)
            elif count >= policy.abnormal_threshold:
                retry_after = max(1, math.ceil((start_value + window - now).total_seconds()))
                repository.save_login_limit(login_key, start_value, count, now + timedelta(minutes=policy.lockout_minutes))
                error = AccessError(429, "TENANT_LOGIN_RATE_LIMITED", "尝试次数过多，请稍后再试", retry_after=retry_after)
            else:
                member = repository.find_login_member(tenant_code, username)
                password_hash = member["password_hash"] if member and member["password_hash"] else _DUMMY_HASH
                password_valid = _verify(password_hash, data.password)
                tenant_valid = False
                if member:
                    tenant_valid = (
                        member["tenant_status"] in _VALID_TENANT_STATUSES
                        and member["valid_from"] <= now.date() <= member["valid_until"]
                    )
                if member and member["member_status"] == "active" and password_valid and tenant_valid:
                    token = secrets.token_urlsafe(32)
                    session_id = str(uuid4())
                    repository.save_login_limit(login_key, now, 0, None)
                    lifetime = timedelta(minutes=policy.absolute_timeout_minutes)
                    repository.create_session(
                        session_id, member["tenant_id"], member["member_id"], _digest(token),
                        user_agent[:255] if user_agent else None, now, now + lifetime,
                        member["member_auth_epoch"], policy.version,
                    )
                    actions = repository.resolve_actions(member["tenant_id"], member["member_id"], now)
                    scopes = visible_scope_models(repository.visible_scopes(member["tenant_id"], member["member_id"], now))
                    repository.audit(
                        request_id, "tenant", member["member_id"], None, member["tenant_id"],
                        "tenant.login", "tenant_member", member["member_id"], "success", now,
                    )
                    return (
                        _access_response(member, actions, scopes), token,
                        int(lifetime.total_seconds()),
                    )
                if count == 0:
                    start_value = now
                next_count = count + 1
                next_locked = now + timedelta(minutes=policy.lockout_minutes) if next_count >= policy.abnormal_threshold else None
                repository.save_login_limit(login_key, start_value, next_count, next_locked)
                repository.audit(
                    request_id, "tenant", member["member_id"] if member else None, None,
                    member["tenant_id"] if member else None, "tenant.login", "tenant", tenant_code,
                    "denied", now, reason="INVALID_CREDENTIALS",
                )
                error = AccessError(401, "INVALID_CREDENTIALS", "租户、账号或密码错误")
        if error is not None:
            raise error
        raise AccessError(401, "INVALID_CREDENTIALS", "租户、账号或密码错误")

    def me(self, token: str | None) -> TenantAccessResponse:
        with self._database.transaction() as connection:
            context = self.require_session(TenantAuthRepository(connection), token)
            row = _context_row(context)
            return _access_response(row, set(context.actions), list(context.scopes))

    def sessions(self, token: str | None) -> TenantSessionsResponse:
        with self._database.transaction() as connection:
            repository = TenantAuthRepository(connection)
            context = self.require_session(repository, token)
            now = now_utc()
            policy = SecurityPolicyRepository(connection).tenant_policy(context.tenant_id)
            absolute_lifetime = timedelta(minutes=policy.absolute_timeout_minutes)
            now = now_utc()
            return TenantSessionsResponse(items=[
                TenantSession(
                    id=row["id"], created_at=utc(row["created_at"]),
                    last_seen_at=utc(row["last_seen_at"]),
                    expires_at=utc(min(row["expires_at"], row["created_at"] + absolute_lifetime)),
                    user_agent=row["user_agent"], current=row["id"] == context.session_id,
                )
                for row in repository.list_sessions(
                    context.tenant_id, context.member_id, now,
                    now - timedelta(minutes=policy.idle_timeout_minutes),
                )
                if row["created_at"] + absolute_lifetime > now
            ])

    def revoke(
        self, token: str | None, session_id: str, reason: str, proof: str | None,
        request_id: str, request_method: str, request_path: str,
    ) -> bool:
        context = None
        try:
            with self._database.transaction() as connection:
                repository = TenantAuthRepository(connection)
                context = self.require_session(repository, token)
                target = repository.find_owned_session(
                    context.tenant_id, context.member_id, session_id,
                )
                if target is None:
                    raise AccessError(404, "SESSION_NOT_FOUND", "未找到该会话")
                member = repository.find_session_member(
                    context.tenant_id, context.member_id,
                )
                if member is None:
                    raise AccessError(404, "SESSION_NOT_FOUND", "未找到该会话")
                from app.services.reauth import ReauthService
                ReauthService(self._database).consume(
                    connection, proof, actor_type="tenant", account_id=None,
                    member_id=context.member_id, tenant_id=context.tenant_id,
                    session_id=context.session_id or "", auth_epoch=int(member["auth_epoch"]),
                    action="tenant.session.revoke", resource_type="tenant_session",
                    resource_id=session_id, resource_version=None,
                    request_method=request_method, request_path=request_path,
                )
                now = now_utc()
                if target["revoked_at"] is None:
                    repository.revoke_session(session_id, now)
                    repository.audit(
                        request_id, "tenant", context.member_id, None, context.tenant_id,
                        "tenant.session.revoke", "tenant_session", session_id, "success", now,
                        reason=reason,
                    )
                return context.session_id == session_id
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action="tenant.session.revoke",
                target_type="tenant_session", target_id=session_id,
                outcome="denied" if error.status in {401, 403, 404} else "rejected",
                reason=error.code, tenant_id=context.tenant_id if context else None,
                actor_member_id=context.member_id if context else None,
            )
            raise

    def logout(self, token: str | None, request_id: str) -> None:
        with self._database.transaction() as connection:
            repository = TenantAuthRepository(connection)
            context = self.require_session(repository, token)
            now = now_utc()
            repository.revoke_session(context.session_id, now)
            repository.audit(
                request_id, "tenant", context.member_id, None, context.tenant_id,
                "tenant.logout", "tenant_session", context.session_id, "success", now,
            )

    def verify_invitation(self, data: InvitationVerifyRequest, request_id: str) -> InvitationVerifyResponse:
        try:
            with self._database.transaction() as connection:
                row = TenantAuthRepository(connection).find_invitation_by_hash(_digest(data.token))
                _validate_invitation(row)
                return InvitationVerifyResponse(
                    tenant=TenantContext(
                        id=row["tenant_id"], code=row["tenant_code"], name=row["tenant_name"],
                        status=row["tenant_status"],
                    ),
                    username=row["username"], display_name=row["display_name"],
                    expires_at=utc(row["expires_at"]),
                )
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action="tenant.invitation.verify",
                target_type="tenant_invitation", target_id=_digest(data.token).hex(),
                outcome="rejected", reason=error.code,
            )
            raise

    def activate(
        self, data: InvitationActivateRequest, user_agent: str | None, request_id: str,
    ) -> tuple[TenantAccessResponse, str, int]:
        try:
            with self._database.transaction() as connection:
                repository = TenantAuthRepository(connection)
                row = repository.find_invitation_by_hash(_digest(data.token))
                _validate_invitation(row)
                if not _password_policy_valid(data.password):
                    raise AccessError(
                        422, "PASSWORD_POLICY",
                        "密码需为12至128个字符，且包含大小写字母、数字、符号中的至少三类",
                    )
                now = now_utc()
                repository.activate_invitation(
                    row["id"], row["tenant_id"], row["member_id"], PASSWORDS.hash(data.password), now,
                )
                token = secrets.token_urlsafe(32)
                session_id = str(uuid4())
                activate_policy = SecurityPolicyRepository(connection).tenant_policy(row["tenant_id"])
                repository.create_session(
                    session_id, row["tenant_id"], row["member_id"], _digest(token),
                    user_agent[:255] if user_agent else None, now,
                    now + timedelta(minutes=activate_policy.absolute_timeout_minutes),
                    row["member_auth_epoch"], activate_policy.version,
                )
                actions = repository.resolve_actions(row["tenant_id"], row["member_id"], now)
                scopes = visible_scope_models(
                    repository.visible_scopes(row["tenant_id"], row["member_id"], now),
                )
                repository.audit(
                    request_id, "tenant", row["member_id"], None, row["tenant_id"],
                    "tenant.invitation.activate", "tenant_invitation", row["id"], "success", now,
                )
                member = {
                    "tenant_id": row["tenant_id"], "tenant_code": row["tenant_code"],
                    "tenant_name": row["tenant_name"], "tenant_status": row["tenant_status"],
                    "member_id": row["member_id"], "username": row["username"],
                    "display_name": row["display_name"],
                }
                return (
                    _access_response(member, actions, scopes), token,
                    int(timedelta(minutes=activate_policy.absolute_timeout_minutes).total_seconds()),
                )
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action="tenant.invitation.activate",
                target_type="tenant_invitation", target_id=_digest(data.token).hex(),
                outcome="rejected", reason=error.code,
            )
            raise

    @classmethod
    def require_session(
        cls, repository: TenantAuthRepository, token: str | None, *, touch: bool = True,
    ) -> AccessContext:
        if not token or not _TOKEN_PATTERN.fullmatch(token):
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        owner = repository.find_session_owner(_digest(token))
        if owner is None:
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        member = repository.find_session_member(owner["tenant_id"], owner["member_id"])
        if member is None:
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        now = now_utc()
        session = repository.find_owned_session(owner["tenant_id"], owner["member_id"], owner["id"])
        if session is not None and session["auth_epoch"] != member["auth_epoch"]:
            raise AccessError(401, "AUTH_EPOCH_STALE", "登录状态已失效，请重新登录")
        if member["status"] != "active":
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        if (
            member["tenant_status"] not in _VALID_TENANT_STATUSES
            or not member["valid_from"] <= now.date() <= member["valid_until"]
        ):
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        policy = SecurityPolicyRepository(repository._connection).tenant_policy(member["tenant_id"])
        absolute_lifetime = timedelta(minutes=policy.absolute_timeout_minutes)
        idle_lifetime = timedelta(minutes=policy.idle_timeout_minutes)
        if (
            session is None or session["revoked_at"] is not None
            or session["expires_at"] <= now
            or session["created_at"] + absolute_lifetime <= now
            or session["last_seen_at"] <= now - idle_lifetime
        ):
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        if touch:
            repository.touch_session(session["id"], now)
        actions = frozenset(repository.resolve_actions(owner["tenant_id"], owner["member_id"], now))
        scopes = tuple(visible_scope_models(
            repository.visible_scopes(owner["tenant_id"], owner["member_id"], now),
        ))
        return AccessContext(
            tenant_id=member["tenant_id"], tenant_code=member["tenant_code"],
            tenant_name=member["tenant_name"], tenant_status=member["tenant_status"],
            member_id=member["member_id"], username=member["username"],
            display_name=member["display_name"], actions=actions, scopes=scopes,
            session_id=session["id"],
        )


def _access_response(member: dict, actions: set[str] | frozenset[str], scopes: list) -> TenantAccessResponse:
    return TenantAccessResponse(
        account=TenantAccount(
            id=member["member_id"], username=member["username"], display_name=member["display_name"],
        ),
        tenant=TenantContext(
            id=member["tenant_id"], code=member["tenant_code"], name=member["tenant_name"],
            status=member["tenant_status"],
        ),
        permissions=access_permissions(actions),
        visible_scopes=scopes,
    )


def _context_row(context: AccessContext) -> dict:
    return {
        "tenant_id": context.tenant_id, "tenant_code": context.tenant_code,
        "tenant_name": context.tenant_name, "tenant_status": context.tenant_status,
        "member_id": context.member_id, "username": context.username,
        "display_name": context.display_name,
    }


def _validate_invitation(row: dict | None) -> None:
    if row is None:
        raise AccessError(404, "INVITATION_INVALID", "邀请无效")
    if row["status"] == "revoked" or row["revoked_at"] is not None:
        raise AccessError(410, "INVITATION_REVOKED", "邀请已撤销")
    if row["status"] == "accepted" or row["used_at"] is not None:
        raise AccessError(409, "INVITATION_USED", "邀请已使用")
    if row["status"] == "expired" or row["expires_at"] <= now_utc():
        raise AccessError(410, "INVITATION_EXPIRED", "邀请已过期")
    if row["status"] != "pending" or row["member_status"] != "invited":
        raise AccessError(409, "INVITATION_USED", "邀请已使用")
    if row["tenant_status"] not in _VALID_TENANT_STATUSES:
        raise AccessError(404, "INVITATION_INVALID", "邀请无效")


def _password_policy_valid(password: str) -> bool:
    categories = sum((
        any(character.islower() for character in password),
        any(character.isupper() for character in password),
        any(character.isdigit() for character in password),
        any(not character.isalnum() for character in password),
    ))
    return 12 <= len(password) <= 128 and categories >= 3


def _verify(password_hash: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return False


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()
