from datetime import datetime, timedelta

from app.config import Settings
from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.services.access import audit_success, now_utc, record_failure
from app.services.invitation_delivery import ControlledInvitationDelivery, InvitationOutboxCipher


class InvitationOutboxService:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._delivery = ControlledInvitationDelivery(settings)
        self._cipher = InvitationOutboxCipher(settings)

    def export_token(self, invitation_id: str) -> str:
        with self._database.transaction() as connection:
            outbox = TenantOperationsRepository(connection).find_invitation_outbox(invitation_id)
        if outbox is None:
            raise ValueError("邀请投递记录不存在")
        return self._cipher.decrypt(outbox["encrypted_token"])

    def attempt(
        self, tenant_id: str, invitation_id: str, request_id: str, *,
        actor_member_id: str | None = None, actor_account_id: str | None = None,
    ) -> datetime | None:
        now = now_utc()
        with self._database.transaction() as connection:
            repository = TenantOperationsRepository(connection)
            outbox = repository.find_invitation_outbox(invitation_id, for_update=True)
            if outbox is None or outbox["status"] == "delivered":
                return None
            if (
                outbox["status"] == "processing"
                and outbox["lease_until"] is not None
                and outbox["lease_until"] > now
            ):
                return None
            repository.mark_outbox_processing(
                outbox["id"], now + timedelta(minutes=2), now,
            )
        try:
            token = self._cipher.decrypt(outbox["encrypted_token"])
            delivered_at = self._delivery.deliver(
                tenant_id, invitation_id, outbox["username"], token, outbox["provider"],
            )
        except Exception as error:
            now = now_utc()
            retry_at = now + timedelta(minutes=min(60, 2 ** min(int(outbox["attempts"]), 5)))
            with self._database.transaction() as connection:
                repository = TenantOperationsRepository(connection)
                repository.mark_outbox_retry(
                    outbox["id"], type(error).__name__, retry_at, now,
                )
                TenantAuthRepository(connection).audit(
                    request_id, "tenant" if actor_member_id else ("platform" if actor_account_id else "system"),
                    actor_member_id, actor_account_id, tenant_id, "tenant.invitation.deliver",
                    "tenant_invitation", invitation_id, "failed", now,
                    reason="INVITATION_DELIVERY_FAILED",
                )
            return None
        now = now_utc()
        with self._database.transaction() as connection:
            repository = TenantOperationsRepository(connection)
            repository.mark_outbox_delivered(outbox["id"], now)
            repository.mark_invitation_delivered(invitation_id, delivered_at, outbox["provider"])
            TenantAuthRepository(connection).audit(
                request_id, "tenant" if actor_member_id else ("platform" if actor_account_id else "system"),
                actor_member_id, actor_account_id, tenant_id, "tenant.invitation.deliver",
                "tenant_invitation", invitation_id, "success", now,
                after={"status": "pending", "deliveryProvider": outbox["provider"]},
            )
        return delivered_at