from datetime import datetime

from pymysql.connections import Connection


class AuthRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock_login_limit(self, username_hash: bytes, now: datetime) -> dict:
        self._write(
            "INSERT INTO platform_login_limits (username_hash, window_started_at, failure_count) VALUES (%s, %s, 0) "
            "ON DUPLICATE KEY UPDATE failure_count = failure_count",
            (username_hash, now),
        )
        return self._one(
            "SELECT window_started_at, failure_count, locked_until FROM platform_login_limits "
            "WHERE username_hash = %s FOR UPDATE",
            (username_hash,),
        )

    def save_login_limit(
        self, username_hash: bytes, start: datetime, count: int,
        locked_until: datetime | None = None,
    ) -> None:
        self._write(
            "UPDATE platform_login_limits SET window_started_at = %s, failure_count = %s, "
            "locked_until = %s WHERE username_hash = %s",
            (start, count, locked_until, username_hash),
        )

    def find_login_account(self, username: str) -> dict | None:
        return self._one(
            "SELECT id, username, display_name, password_hash, status, auth_epoch FROM platform_accounts "
            "WHERE username = %s FOR UPDATE",
            (username,),
        )

    def create_account(self, account_id: str, username: str, display_name: str,
                       password_hash: str, now: datetime) -> None:
        self._write(
            "INSERT INTO platform_accounts (id, username, display_name, password_hash, created_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            (account_id, username, display_name, password_hash, now),
        )

    def update_password_hash(self, account_id: str, password_hash: str) -> None:
        self._write(
            "UPDATE platform_accounts SET password_hash = %s WHERE id = %s",
            (password_hash, account_id),
        )

    def create_session(self, session_id: str, account_id: str, token_hash: bytes,
                       agent: str | None, now: datetime, expires_at: datetime,
                       auth_epoch: int, policy_version: int) -> None:
        self._write(
            "INSERT INTO platform_sessions "
            "(id, account_id, token_hash, user_agent, created_at, last_seen_at, expires_at, "
            "auth_epoch, policy_version) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (session_id, account_id, token_hash, agent, now, now, expires_at,
             auth_epoch, policy_version),
        )

    def session_owner(self, token_hash: bytes) -> dict | None:
        return self._one(
            "SELECT id, account_id FROM platform_sessions WHERE token_hash = %s",
            (token_hash,),
        )

    def lock_account(self, account_id: str) -> dict | None:
        return self._one(
            "SELECT id, username, display_name, status, auth_epoch FROM platform_accounts "
            "WHERE id = %s FOR UPDATE",
            (account_id,),
        )

    def find_owned_session(self, account_id: str, session_id: str) -> dict | None:
        return self._one(
            "SELECT id, created_at, last_seen_at, expires_at, revoked_at, auth_epoch, "
            "policy_version FROM platform_sessions "
            "WHERE account_id = %s AND id = %s",
            (account_id, session_id),
        )

    def touch_session(self, session_id: str, now: datetime) -> None:
        self._write("UPDATE platform_sessions SET last_seen_at = %s WHERE id = %s", (now, session_id))

    def list_sessions(self, account_id: str, now: datetime, idle_since: datetime) -> list[dict]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, created_at, last_seen_at, expires_at, user_agent, policy_version "
                "FROM platform_sessions WHERE account_id = %s AND revoked_at IS NULL "
                "AND last_seen_at > %s ORDER BY last_seen_at DESC, id DESC",
                (account_id, idle_since),
            )
            return list(cursor.fetchall())

    def revoke_session(self, session_id: str, now: datetime) -> None:
        self._write("UPDATE platform_sessions SET revoked_at = %s WHERE id = %s", (now, session_id))

    def audit(self, action: str, outcome: str, now: datetime, *,
              account_id: str | None = None, session_id: str | None = None,
              reason: str | None = None) -> None:
        self._write(
            "INSERT INTO platform_audit_events "
            "(actor_account_id, target_session_id, action, outcome, reason, happened_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (account_id, session_id, action, outcome, reason, now),
        )

    def _one(self, sql: str, parameters: tuple) -> dict | None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
