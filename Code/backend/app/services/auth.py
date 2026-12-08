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

    def login(self, data: LoginRequest, user_agent: str | None) -> tuple[Account, str]:
        username = data.username.lower()
        username_hash = _digest(username)
        with self._database.transaction() as connection:
            repo = AuthRepository(connection)
            limit = repo.lock_login_limit(username_hash, _now())
            now = _now()
            start = limit["window_started_at"]
            count = limit["failure_count"]
            if start + LOGIN_WINDOW <= now:
                start, count = now, 0

            if count >= LOGIN_LIMIT:
                retry_after = max(1, math.ceil((start + LOGIN_WINDOW - now).total_seconds()))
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
                    repo.save_login_limit(username_hash, now, 0)
                    repo.create_session(session_id, account["id"], _digest(token),
                                        user_agent[:255] if user_agent else None,
                                        now, now + SESSION_LIFETIME, account["auth_epoch"])
                    repo.audit("login", "success", now, account_id=account["id"], session_id=session_id)
                    return _public_account(account), token
                if count == 0:
                    start = now
                repo.save_login_limit(username_hash, start, count + 1)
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
            return [
                Session(
                    id=row["id"], createdAt=_utc(row["created_at"]), lastSeenAt=_utc(row["last_seen_at"]),
                    expiresAt=_utc(row["expires_at"]), userAgent=row["user_agent"], current=row["id"] == current,
                )
                for row in repo.list_sessions(account["id"], now, now - IDLE_TIMEOUT)
            ]

    def revoke(self, token: str | None, target_id: str, reason: str) -> bool:
        with self._database.transaction() as connection:
            repo = AuthRepository(connection)
            account, current, now = self.require_session(repo, token)
            account_id = account["id"]
            target = repo.find_owned_session(account_id, target_id)
            if target:
                if target["revoked_at"] is None:
                    repo.revoke_session(target_id, now)
                    repo.audit("revoke", "success", now, account_id=account_id,
                               session_id=target_id, reason=reason)
                return current == target_id
            repo.audit("revoke", "denied", now, account_id=account_id, session_id=target_id, reason=reason)
        raise AuthError(404, "SESSION_NOT_FOUND", "未找到该会话")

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
        if (
            session is None
            or session["revoked_at"] is not None
            or session["expires_at"] <= now
            or session["last_seen_at"] <= now - IDLE_TIMEOUT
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
