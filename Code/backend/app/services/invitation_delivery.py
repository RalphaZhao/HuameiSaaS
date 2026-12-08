import json
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings
from app.services.access import AccessError


class ControlledInvitationDelivery:
    def __init__(self, settings: Settings) -> None:
        self._provider = settings.invitation_delivery_provider
        self._directory = Path(settings.invitation_delivery_dir) if settings.invitation_delivery_dir else None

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
        if self._directory is None:
            raise AccessError(503, "INVITATION_DELIVERY_UNAVAILABLE", "邀请投递目录未配置")
        self._directory.mkdir(parents=True, exist_ok=True)
        delivered_at = datetime.now(UTC).replace(tzinfo=None)
        payload = {
            "tenantId": tenant_id,
            "invitationId": invitation_id,
            "username": username,
            "token": token,
            "deliveredAt": delivered_at.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z"),
        }
        target = self._directory / f"{tenant_id}--{invitation_id}.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
        return delivered_at