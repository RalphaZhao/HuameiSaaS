from datetime import datetime
from typing import Any

from pymysql.connections import Connection


class ReauthRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def create_challenge(self, values: dict[str, Any]) -> None:
        self._write(
            "INSERT INTO reauth_challenges "
            "(id, actor_type, actor_account_id, actor_member_id, tenant_id, session_id, "
            "auth_epoch, policy_version, action, resource_type, resource_id, resource_version, "
            "status, attempts, max_attempts, expires_at, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', 0, %s, %s, %s)",
            (values["id"], values["actor_type"], values["actor_account_id"],
             values["actor_member_id"], values["tenant_id"], values["session_id"],
             values["auth_epoch"], values["policy_version"], values["action"],
             values["resource_type"], values["resource_id"], values["resource_version"],
             values["max_attempts"], values["expires_at"], values["created_at"]),
        )

    def challenge(self, challenge_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            "SELECT id, actor_type, actor_account_id, actor_member_id, tenant_id, session_id, "
            "auth_epoch, policy_version, action, resource_type, resource_id, resource_version, "
            "status, attempts, max_attempts, proof_hash, expires_at, proof_expires_at, "
            "verified_at, used_at, created_at FROM reauth_challenges WHERE id = %s"
            + (" FOR UPDATE" if for_update else ""),
            (challenge_id,),
        )

    def challenge_by_proof(self, proof_hash: bytes) -> dict | None:
        return self._one(
            "SELECT id, actor_type, actor_account_id, actor_member_id, tenant_id, session_id, "
            "auth_epoch, policy_version, action, resource_type, resource_id, resource_version, "
            "status, attempts, max_attempts, proof_hash, expires_at, proof_expires_at, "
            "verified_at, used_at, created_at FROM reauth_challenges "
            "WHERE proof_hash = %s FOR UPDATE",
            (proof_hash,),
        )

    def mark_verified(
        self, challenge_id: str, proof_hash: bytes, now: datetime, proof_expires_at: datetime,
    ) -> None:
        self._write(
            "UPDATE reauth_challenges SET status = 'verified', proof_hash = %s, "
            "verified_at = %s, proof_expires_at = %s WHERE id = %s AND status = 'pending'",
            (proof_hash, now, proof_expires_at, challenge_id),
        )

    def mark_attempt(self, challenge_id: str, attempts: int, failed: bool, now: datetime) -> None:
        self._write(
            "UPDATE reauth_challenges SET attempts = %s, status = %s WHERE id = %s",
            (attempts, "failed" if failed else "pending", challenge_id),
        )

    def mark_used(self, challenge_id: str, now: datetime) -> None:
        self._write(
            "UPDATE reauth_challenges SET status = 'used', used_at = %s "
            "WHERE id = %s AND status = 'verified'",
            (now, challenge_id),
        )

    def platform_password_hash(self, account_id: str) -> str | None:
        row = self._one(
            "SELECT password_hash FROM platform_accounts WHERE id = %s AND status = 'active'",
            (account_id,),
        )
        return row["password_hash"] if row else None

    def tenant_password_hash(self, tenant_id: str, member_id: str) -> str | None:
        row = self._one(
            "SELECT password_hash FROM tenant_members WHERE tenant_id = %s AND id = %s "
            "AND status = 'active'",
            (tenant_id, member_id),
        )
        return row["password_hash"] if row else None

    def _one(self, sql: str, parameters: tuple) -> dict | None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)