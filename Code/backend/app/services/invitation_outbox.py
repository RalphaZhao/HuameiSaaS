from datetime import datetime, timedelta
from uuid import uuid4

from app.config import Settings
from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.services.access import AccessError, audit_success, now_utc, record_failure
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
        respect_backoff: bool = False,
    ) -> datetime | None:
        now = now_utc()
        with self._database.transaction() as connection:
            repository = TenantOperationsRepository(connection)
            outbox = repository.find_invitation_outbox(invitation_id, for_update=True)
            if outbox is None or outbox["status"] == "delivered":
                return None
            if respect_backoff and outbox["next_attempt_at"] > now:
                raise AccessError(
                    409, "INVITATION_RETRY_NOT_DUE",
                    f"Retry is not due until {outbox['next_attempt_at'].isoformat()}Z",
                )
            if (
                outbox["status"] == "processing"
                and outbox["lease_until"] is not None
                and outbox["lease_until"] > now
            ):
                if respect_backoff:
                    raise AccessError(
                        409, "INVITATION_RETRY_IN_PROGRESS", "Invitation delivery is already in progress",
                    )
                return None
            lease_token = str(uuid4())
            repository.mark_outbox_processing(
                outbox["id"], now + timedelta(minutes=10), lease_token, now,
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
                updated = repository.mark_outbox_retry(
                    outbox["id"], lease_token, type(error).__name__, retry_at, now,
                )
                if updated:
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
            updated = repository.mark_outbox_delivered(outbox["id"], lease_token, now)
            if not updated:
                return None
            repository.mark_invitation_delivered(invitation_id, delivered_at, outbox["provider"])
            TenantAuthRepository(connection).audit(
                request_id, "tenant" if actor_member_id else ("platform" if actor_account_id else "system"),
                actor_member_id, actor_account_id, tenant_id, "tenant.invitation.deliver",
                "tenant_invitation", invitation_id, "success", now,
                after={"status": "pending", "deliveryProvider": outbox["provider"]},
            )
        return delivered_at
