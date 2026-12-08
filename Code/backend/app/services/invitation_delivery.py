import base64
import hashlib
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings
from app.services.access import AccessError


class ControlledInvitationDelivery:
    def __init__(self, settings: Settings) -> None:
        self._provider = settings.invitation_delivery_provider

    @property
    def provider_name(self) -> str:
        return self._provider

    def deliver(
        self, tenant_id: str, invitation_id: str, username: str, token: str,
        requested_provider: str | None = None,
    ) -> datetime:
        provider = requested_provider or self._provider
        if provider != "controlled":
            raise AccessError(503, "INVITATION_DELIVERY_UNAVAILABLE", "邀请投递渠道未配置")
        return datetime.now(UTC).replace(tzinfo=None)


class InvitationOutboxCipher:
    def __init__(self, settings: Settings) -> None:
        self._secret = settings.invitation_outbox_key

    def encrypt(self, token: str) -> bytes:
        return self._fernet().encrypt(token.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet().decrypt(ciphertext).decode("utf-8")
        except InvalidToken:
            raise AccessError(500, "INVITATION_OUTBOX_KEY_INVALID", "邀请投递材料无法解密") from None

    def _fernet(self) -> Fernet:
        if self._secret is None:
            raise AccessError(503, "INVITATION_OUTBOX_UNAVAILABLE", "邀请投递密钥未配置")
        digest = hashlib.sha256(self._secret.get_secret_value().encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(digest))