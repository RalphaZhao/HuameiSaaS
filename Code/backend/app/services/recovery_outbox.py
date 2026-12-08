import base64
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings
from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.services.access import AccessError, now_utc


class ManualRecoveryDelivery:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def provider_name(self) -> str:
        return self._settings.recovery_provider

    def deliver(self, recovery_request_id: str, token: str) -> datetime:
        if self._settings.recovery_provider != "manual" or not self._settings.recovery_delivery_dir:
            raise AccessError(
                503, "RECOVERY_DELIVERY_UNAVAILABLE", "找回投递渠道未配置",
            )
        root = Path(self._settings.recovery_delivery_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        target = (root / f"recovery-{recovery_request_id}.txt").resolve()
        if root not in target.parents:
            raise AccessError(500, "RECOVERY_DELIVERY_INVALID", "找回投递目录无效")
        target.write_text(token, encoding="utf-8")
        return datetime.now(UTC).replace(tzinfo=None)


class RecoveryOutboxCipher:
    def __init__(self, settings: Settings) -> None:
        self._secret = settings.recovery_outbox_key

    def encrypt(self, token: str) -> bytes:
        return self._fernet().encrypt(token.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet().decrypt(ciphertext).decode("utf-8")
        except InvalidToken:
            raise AccessError(
                500, "RECOVERY_OUTBOX_KEY_INVALID", "找回投递材料无法解密",
            ) from None

    def _fernet(self) -> Fernet:
        if self._secret is None:
            raise AccessError(
                503, "RECOVERY_OUTBOX_UNAVAILABLE", "找回投递密钥未配置",
            )
        digest = hashlib.sha256(self._secret.get_secret_value().encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


class RecoveryOutboxService:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._delivery = ManualRecoveryDelivery(settings)
        self._cipher = RecoveryOutboxCipher(settings)

    def enqueue(self, connection, recovery_request_id: str, token: str, now: datetime) -> str:
        outbox_id = str(uuid4())
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO recovery_outbox "
                "(id, recovery_request_id, provider, encrypted_token, status, attempts, "
                "next_attempt_at, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, 'pending', 0, %s, %s, %s)",
                (
                    outbox_id, recovery_request_id, self._delivery.provider_name,
                    self._cipher.encrypt(token), now, now, now,
                ),
            )
        return outbox_id

    def attempt(self, recovery_request_id: str, request_id: str) -> bool:
        now = now_utc()
        with self._database.transaction() as connection:
            row = self._find(connection, recovery_request_id, for_update=True)
            if row is None or row["status"] == "delivered":
                return False
            if (
                row["status"] == "processing"
                and row["lease_until"] is not None
                and row["lease_until"] > now
            ):
                return False
            lease_token = str(uuid4())
            self._write(
                connection,
                "UPDATE recovery_outbox SET status = 'processing', attempts = attempts + 1, "
                "lease_until = %s, lease_token = %s, updated_at = %s WHERE id = %s",
                (now + timedelta(minutes=10), lease_token, now, row["id"]),
            )
        try:
            token = self._cipher.decrypt(row["encrypted_token"])
            delivered_at = self._delivery.deliver(recovery_request_id, token)
        except Exception as error:
            now = now_utc()
            retry_at = now + timedelta(minutes=min(60, 2 ** min(int(row["attempts"]), 5)))
            with self._database.transaction() as connection:
                updated = self._write(
                    connection,
                    "UPDATE recovery_outbox SET status = 'failed', lease_until = NULL, "
                    "lease_token = NULL, last_error = %s, next_attempt_at = %s, updated_at = %s "
                    "WHERE id = %s AND lease_token = %s",
                    (type(error).__name__, retry_at, now, row["id"], lease_token),
                )
                if updated:
                    self._write(
                        connection,
                        "UPDATE password_recovery_requests SET delivery_status = 'failed' "
                        "WHERE id = %s",
                        (recovery_request_id,),
                    )
                    TenantAuthRepository(connection).audit(
                        request_id, "system", None, None, None,
                        "auth.recovery.deliver", "password_recovery", recovery_request_id,
                        "failed", now, reason="RECOVERY_DELIVERY_FAILED",
                    )
            return False
        now = now_utc()
        with self._database.transaction() as connection:
            updated = self._write(
                connection,
                "UPDATE recovery_outbox SET status = 'delivered', delivered_at = %s, "
                "lease_until = NULL, lease_token = NULL, last_error = NULL, updated_at = %s "
                "WHERE id = %s AND lease_token = %s",
                (delivered_at, now, row["id"], lease_token),
            )
            if updated:
                self._write(
                    connection,
                    "UPDATE password_recovery_requests SET delivery_status = 'delivered', "
                    "delivered_at = %s WHERE id = %s",
                    (delivered_at, recovery_request_id),
                )
                TenantAuthRepository(connection).audit(
                    request_id, "system", None, None, None,
                    "auth.recovery.deliver", "password_recovery", recovery_request_id,
                    "success", now, reason="RECOVERY_DELIVERED",
                )
        return bool(updated)

    def _find(self, connection, recovery_request_id: str, *, for_update: bool = False):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, recovery_request_id, provider, encrypted_token, status, attempts, "
                "next_attempt_at, lease_until, lease_token, last_error, delivered_at "
                "FROM recovery_outbox WHERE recovery_request_id = %s"
                + (" FOR UPDATE" if for_update else ""),
                (recovery_request_id,),
            )
            return cursor.fetchone()

    @staticmethod
    def _write(connection, sql: str, parameters: tuple) -> int:
        with connection.cursor() as cursor:
            return cursor.execute(sql, parameters)
