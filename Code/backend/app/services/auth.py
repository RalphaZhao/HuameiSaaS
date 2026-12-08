import hashlib
import math
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.database import Database
from app.database.auth import AuthRepository
from app.database.security_policies import SecurityPolicyRepository
from app.models.auth import Account, LoginRequest, Session


IDLE_TIMEOUT = timedelta(minutes=30)
SESSION_LIFETIME = timedelta(hours=8)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LIMIT = 5
PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
_DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
_TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_-]{43}")


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.retry_after = retry_after


class AuthService:
    def __init__(self, database: Database):
        self._database = database

    def login(
        self, data: LoginRequest, user_agent: str | None,
    ) -> tuple[Account, str, int]:
        username = data.username.lower()
        username_hash = _digest(username)
        with self._database.transaction() as connection:
            repo = AuthRepository(connection)
            policy = SecurityPolicyRepository(connection).platform_policy()
            limit = repo.lock_login_limit(username_hash, _now())
            now = _now()
            start_value = limit["window_started_at"]
            count = limit["failure_count"]
            locked_until = limit.get("locked_until")
            window = timedelta(minutes=policy.abnormal_window_minutes)
            if start_value + window <= now:
                start_value, count, locked_until = now, 0, None
            if locked_until is not None and locked_until > now:
                retry_after = max(1, math.ceil((locked_until - now).total_seconds()))
                repo.audit("login", "rate_limited", now)
                error = AuthError(429, "LOGIN_RATE_LIMITED", "尝试次数过多，请稍后再试", retry_after=retry_after)
            elif count >= policy.abnormal_threshold:
                retry_after = max(1, math.ceil((start_value + window - now).total_seconds()))
                repo.save_login_limit(username_hash, start_value, count, now + timedelta(minutes=policy.lockout_minutes))
                repo.audit("login", "rate_limited", now)
                error = AuthError(429, "LOGIN_RATE_LIMITED", "尝试次数过多，请稍后再试", retry_after=retry_after)
            else:
                account = repo.find_login_account(username)
                password_hash = account["password_hash"] if account else _DUMMY_HASH
                valid_password = _verify(password_hash, data.password)
                if account and account["status"] == "active" and valid_password:
                    now = _now()
                    if PASSWORDS.check_needs_rehash(password_hash):
                        repo.update_password_hash(account["id"], PASSWORDS.hash(data.password))
                    token = secrets.token_urlsafe(32)
                    session_id = str(uuid4())
                    repo.save_login_limit(username_hash, now, 0, None)
                    lifetime = timedelta(minutes=policy.absolute_timeout_minutes)
                    repo.create_session(
                        session_id, account["id"], _digest(token),
                        user_agent[:255] if user_agent else None,
                        now, now + lifetime, account["auth_epoch"], policy.version,
                    )
                    repo.audit("login", "success", now, account_id=account["id"], session_id=session_id)
                    return (
                        _public_account(account), token,
                        int(lifetime.total_seconds()),
                    )
                if count == 0:
                    start_value = now
                next_count = count + 1
                next_locked = now + timedelta(minutes=policy.lockout_minutes) if next_count >= policy.abnormal_threshold else None
                repo.save_login_limit(username_hash, start_value, next_count, next_locked)
                repo.audit("login", "denied", now, account_id=account["id"] if account else None)
                error = AuthError(401, "INVALID_CREDENTIALS", "账号或密码错误")

        raise error

    def me(self, token: str | None) -> Account:
        with self._database.transaction() as connection:
            account, _, _ = self.require_session(AuthRepository(connection), token)
            return _public_account(account)

    def sessions(self, token: str | None) -> list[Session]:
        with self._database.transaction() as connection:
            repo = AuthRepository(connection)
            account, current, now = self.require_session(repo, token)
            policy = SecurityPolicyRepository(connection).platform_policy()
            absolute_lifetime = timedelta(minutes=policy.absolute_timeout_minutes)
            idle_since = now - timedelta(minutes=policy.idle_timeout_minutes)
            return [
                Session(
                    id=row["id"], createdAt=_utc(row["created_at"]), lastSeenAt=_utc(row["last_seen_at"]),
                    expiresAt=_utc(min(row["expires_at"], row["created_at"] + absolute_lifetime)),
                    userAgent=row["user_agent"], current=row["id"] == current,
                )
                for row in repo.list_sessions(account["id"], now, idle_since)
                if row["created_at"] + absolute_lifetime > now
            ]

    def revoke(
        self, token: str | None, target_id: str, reason: str, proof: str | None,
        request_id: str, request_method: str, request_path: str,
    ) -> bool:
        from app.database.reauth import ReauthRepository
        from app.services.access import AccessError, record_failure
        from app.services.reauth import ReauthService

        account_id: str | None = None
        try:
            with self._database.transaction() as connection:
                repo = AuthRepository(connection)
                account, current, now = self.require_session(repo, token)
                account_id = account["id"]
                target = repo.find_owned_session(account_id, target_id)
                if target is None:
                    raise AuthError(404, "SESSION_NOT_FOUND", "未找到该会话")
                ReauthService(self._database).consume(
                    connection, proof, actor_type="platform", account_id=account_id,
                    member_id=None, tenant_id=None, session_id=current,
                    auth_epoch=int(account["auth_epoch"]),
                    action="platform.session.revoke", resource_type="platform_session",
                    resource_id=target_id, resource_version=None,
                    request_method=request_method, request_path=request_path,
                )
                if target["revoked_at"] is None:
                    repo.revoke_session(target_id, now)
                    repo.audit("revoke", "success", now, account_id=account_id,
                               session_id=target_id, reason=reason)
                return current == target_id
        except (AuthError, AccessError) as error:
            record_failure(
                self._database, request_id=request_id, action="platform.session.revoke",
                target_type="platform_session", target_id=target_id,
                outcome="denied" if error.status in {401, 403, 404} else "rejected",
                reason=error.code, actor_account_id=account_id,
            )
            raise

    def logout(self, token: str | None) -> None:
        with self._database.transaction() as connection:
            repo = AuthRepository(connection)
            active = self._active_session(repo, token)
            if active:
                account, session_id, now = active
                repo.revoke_session(session_id, now)
                repo.audit("logout", "success", now, account_id=account["id"], session_id=session_id)

    @classmethod
    def require_session(cls, repo: AuthRepository, token: str | None) -> tuple[dict, str, datetime]:
        active = cls._active_session(repo, token)
        if active is None:
            raise AuthError(401, "UNAUTHENTICATED", "请重新登录")
        _, session_id, now = active
        repo.touch_session(session_id, now)
        return active

    @staticmethod
    def _active_session(repo: AuthRepository, token: str | None) -> tuple[dict, str, datetime] | None:
        if not token or not _TOKEN_PATTERN.fullmatch(token):
            return None
        owner = repo.session_owner(_digest(token))
        if owner is None:
            return None
        # Serialize all session changes for one account before reading session state.
        account = repo.lock_account(owner["account_id"])
        if account is None:
            return None
        session = repo.find_owned_session(account["id"], owner["id"])
        now = _now()
        if session is not None and session["auth_epoch"] != account["auth_epoch"]:
            raise AuthError(401, "AUTH_EPOCH_STALE", "登录状态已失效，请重新登录")
        if account["status"] != "active":
            return None
        policy = SecurityPolicyRepository(repo._connection).platform_policy()
        absolute_lifetime = timedelta(minutes=policy.absolute_timeout_minutes)
        idle_lifetime = timedelta(minutes=policy.idle_timeout_minutes)
        if (
            session is None
            or session["revoked_at"] is not None
            or session["expires_at"] <= now
            or session["created_at"] + absolute_lifetime <= now
            or session["last_seen_at"] <= now - idle_lifetime
        ):
            return None
        return account, session["id"], now


def _verify(password_hash: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return False


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC)


def _public_account(account: dict) -> Account:
    return Account(id=account["id"], username=account["username"], displayName=account["display_name"])
