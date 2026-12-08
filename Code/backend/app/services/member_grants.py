import hashlib
import json
from datetime import datetime, time
from uuid import uuid4

from app.database import Database
from app.database.member_grants import MemberGrantRepository
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.models.governance import (
    GrantAppendRequest,
    GrantBundle,
    GrantDraft,
    GrantPermissions,
    GrantReplaceRequest,
    GrantRevokeRequest,
    MemberGrant,
    RoleSummary,
)
from app.services.access import (
    AccessError,
    ActorContext,
    now_utc,
    record_failure,
    require_action,
    scope_allows_department_manage,
    scope_allows_organization_manage,
    scope_allows_store_manage,
    scope_allows_tenant_global,
    utc,
)
from app.services.actors import resolve_platform_actor, resolve_tenant_actor
from app.services.grant_common import grant_status, not_found, utc_naive


GRANT_READ = "tenant.member.grant.read"
GRANT_MANAGE = "tenant.member.grant.manage"


class MemberGrantService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_grants(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
    ) -> GrantBundle:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            require_action(actor, GRANT_READ)
            repository = MemberGrantRepository(connection)
            member = repository.find_member(actor.tenant_id if not platform else tenant_id, member_id)
            if member is None or not self._member_visible(actor, repository.grants(member["tenant_id"], member_id)):
                raise not_found()
            return self._bundle(repository, member, actor, now_utc())

    def append(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        idempotency_key: str | None, request_id: str, data: GrantAppendRequest,
    ) -> tuple[GrantBundle, bool]:
        return self._write_grants(
            tenant_id, member_id, token, platform, idempotency_key, request_id,
            "tenant.member.grant.append", data, append=True,
        )

    def replace(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        idempotency_key: str | None, request_id: str, data: GrantReplaceRequest,
    ) -> tuple[GrantBundle, bool]:
        return self._write_grants(
            tenant_id, member_id, token, platform, idempotency_key, request_id,
            "tenant.member.grant.replace", data, append=False,
        )

    def revoke(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        grant_id: str | None, idempotency_key: str | None, request_id: str,
        data: GrantRevokeRequest,
    ) -> tuple[GrantBundle, bool]:
        actor = None
        operation = "tenant.member.grant.revoke" if grant_id else "tenant.member.grant.revoke_all"
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                require_action(actor, GRANT_MANAGE)
                if not idempotency_key:
                    raise AccessError(428, "IDEMPOTENCY_REQUIRED", "写操作必须提供 Idempotency-Key")
                tenant_id = actor.tenant_id if not platform else tenant_id
                digest = _request_digest(
                    tenant_id, member_id, operation, data.model_dump(mode="json", by_alias=True),
                    grant_id=grant_id,
                )
                repository = MemberGrantRepository(connection)
                tenant = repository.lock_tenant(tenant_id)
                if tenant is None:
                    raise not_found()
                member = repository.find_member(tenant_id, member_id, for_update=True)
                if member is None:
                    raise not_found()
                grants = repository.grants(tenant_id, member_id)
                if not self._member_visible(actor, grants):
                    raise not_found()
                replay = self._replay(connection, actor, tenant_id, idempotency_key, operation, digest, now_utc())
                if replay is not None:
                    return replay, True
                if member["grant_revision"] != data.grant_revision:
                    raise AccessError(409, "GRANT_REVISION_CONFLICT", "授权版本已变化")
                now = now_utc()
                before = self._bundle(repository, member, actor, now).model_dump(mode="json", by_alias=True)
                if grant_id:
                    target = next((row for row in grants if row["id"] == grant_id), None)
                    if target is None:
                        raise not_found()
                    if target["status"] != "revoked" and self._would_remove_last_admin(
                        repository, tenant_id, member_id, target, grants, now,
                    ):
                        raise AccessError(409, "LAST_ADMIN_PROTECTED", "不能撤销最后一位租户管理员的全局授权")
                    changed = repository.revoke_grant(tenant_id, member_id, grant_id, data.reason, now)
                    target_id = grant_id
                else:
                    if self._is_global_admin_effective(grants, now) and repository.count_other_tenant_admins(
                        tenant_id, member_id, now,
                    ) == 0:
                        raise AccessError(409, "LAST_ADMIN_PROTECTED", "不能撤销最后一位租户管理员的全部授权")
                    changed = repository.revoke_all(tenant_id, member_id, data.reason, now) > 0
                    target_id = member_id
                if changed:
                    repository.bump_revision(tenant_id, member_id, now)
                    member = repository.find_member(tenant_id, member_id)
                    result = self._bundle(repository, member, actor, now)
                    self._audit(
                        connection, request_id, actor, operation, target_id, tenant_id, "success", now,
                        reason=data.reason, before=before,
                        after=result.model_dump(mode="json", by_alias=True),
                        role_versions=_grant_role_versions(result),
                        authorization_snapshot=_grant_snapshot(result),
                    )
                    self._complete(connection, actor, tenant_id, idempotency_key, operation, 200, result, now)
                    return result, False
                result = self._bundle(repository, member, actor, now)
                return result, False
        except AccessError as error:
            self._record_rejection(actor, request_id, operation, member_id, tenant_id, platform, error)
            raise

    def _write_grants(
        self, tenant_id: str, member_id: str, token: str | None, platform: bool,
        idempotency_key: str | None, request_id: str, operation: str,
        data: GrantAppendRequest | GrantReplaceRequest, *, append: bool,
    ) -> tuple[GrantBundle, bool]:
        actor = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                require_action(actor, GRANT_MANAGE)
                if not idempotency_key:
                    raise AccessError(428, "IDEMPOTENCY_REQUIRED", "写操作必须提供 Idempotency-Key")
                tenant_id = actor.tenant_id if not platform else tenant_id
                digest = _request_digest(
                    tenant_id, member_id, operation, data.model_dump(mode="json", by_alias=True),
                )
                repository = MemberGrantRepository(connection)
                tenant = repository.lock_tenant(tenant_id)
                if tenant is None:
                    raise not_found()
                member = repository.find_member(tenant_id, member_id, for_update=True)
                if member is None:
                    raise not_found()
                grants = repository.grants(tenant_id, member_id)
                if not self._member_visible(actor, grants):
                    raise not_found()
                replay = self._replay(connection, actor, tenant_id, idempotency_key, operation, digest, now_utc())
                if replay is not None:
                    return replay, True
                if member["grant_revision"] != data.grant_revision:
                    raise AccessError(409, "GRANT_REVISION_CONFLICT", "授权版本已变化")
                now = now_utc()
                before = self._bundle(repository, member, actor, now).model_dump(mode="json", by_alias=True)
                drafts = [data] if append else data.grants
                validated: list[tuple[GrantDraft, dict]] = []
                seen = set()
                for draft in drafts:
                    key = (
                        str(draft.role_id), draft.scope_type,
                        str(draft.organization_id) if draft.organization_id else None,
                        str(draft.store_id) if draft.store_id else None,
                        str(draft.department_id) if draft.department_id else None,
                        utc_naive(draft.starts_at), utc_naive(draft.ends_at),
                    )
                    if key in seen:
                        raise AccessError(409, "DUPLICATE_GRANT", "授权范围与时段重复")
                    seen.add(key)
                    role = self._validate_grant(repository, tenant, actor, draft, now)
                    validated.append((draft, role))
                if not append:
                    current_global_admin = self._is_global_admin_effective(grants, now)
                    new_global_admin = any(
                        role["code"] == "tenant_admin" and draft.scope_type == "tenant"
                        and utc_naive(draft.starts_at) <= now < utc_naive(draft.ends_at)
                        for draft, role in validated
                    )
                    if current_global_admin and not new_global_admin and repository.count_other_tenant_admins(
                        tenant_id, member_id, now,
                    ) == 0:
                        raise AccessError(409, "LAST_ADMIN_PROTECTED", "最后一位租户管理员必须保留租户级有效授权")
                    repository.revoke_all(tenant_id, member_id, "REPLACED", now)
                target_id = member_id
                for draft, role in validated:
                    grant_id = str(uuid4())
                    repository.insert_grant(
                        grant_id, tenant_id, member_id, str(draft.role_id), role["version"],
                        draft.scope_type,
                        str(draft.organization_id) if draft.organization_id else None,
                        str(draft.store_id) if draft.store_id else None,
                        str(draft.department_id) if draft.department_id else None,
                        utc_naive(draft.starts_at), utc_naive(draft.ends_at), draft.basis,
                        actor.account_id, actor.member_id, now,
                    )
                    if append:
                        target_id = grant_id
                repository.bump_revision(tenant_id, member_id, now)
                member = repository.find_member(tenant_id, member_id)
                result = self._bundle(repository, member, actor, now)
                self._audit(
                    connection, request_id, actor, operation, target_id, tenant_id, "success", now,
                    reason=drafts[0].basis, before=before,
                    after=result.model_dump(mode="json", by_alias=True),
                    role_versions=_grant_role_versions(result),
                    authorization_snapshot=_grant_snapshot(result),
                )
                self._complete(connection, actor, tenant_id, idempotency_key, operation, 200, result, now)
                return result, False
        except AccessError as error:
            self._record_rejection(actor, request_id, operation, member_id, tenant_id, platform, error)
            raise

    def _actor(self, connection, token: str | None, tenant_id: str, platform: bool) -> ActorContext:
        return resolve_platform_actor(connection, token, tenant_id) if platform else resolve_tenant_actor(
            TenantAuthRepository(connection), token,
        )

    def _validate_grant(
        self, repository: MemberGrantRepository, tenant: dict, actor: ActorContext,
        draft: GrantDraft, now: datetime,
    ) -> dict:
        role = repository.find_role(tenant["id"], str(draft.role_id))
        if role is None or role["status"] != "active":
            raise not_found()
        starts_at = utc_naive(draft.starts_at)
        ends_at = utc_naive(draft.ends_at)
        if ends_at <= now or starts_at.date() < tenant["valid_from"] or ends_at.date() > tenant["valid_until"]:
            raise AccessError(422, "INVALID_GRANT_PERIOD", "授权时段必须在租户有效期内且尚未结束")
        organization_id = str(draft.organization_id) if draft.organization_id else None
        store_id = str(draft.store_id) if draft.store_id else None
        department_id = str(draft.department_id) if draft.department_id else None
        if not repository.scope_chain_valid(tenant["id"], organization_id, store_id, department_id):
            raise not_found()
        if not actor.unrestricted:
            if draft.scope_type == "tenant":
                allowed = scope_allows_tenant_global(actor)
            elif draft.scope_type == "organization":
                allowed = scope_allows_organization_manage(actor, organization_id)
            elif draft.scope_type == "store":
                allowed = scope_allows_store_manage(actor, organization_id, store_id)
            else:
                allowed = scope_allows_department_manage(actor, organization_id, store_id, department_id)
            if not allowed:
                raise AccessError(403, "SCOPE_EXPANSION_DENIED", "不能授予超出自身管理范围的角色")
        if repository.role_actions(tenant["id"], str(draft.role_id)) - set(actor.actions):
            raise AccessError(403, "SCOPE_EXPANSION_DENIED", "不能授予操作者不具备的角色动作")
        return role

    def _member_visible(self, actor: ActorContext, grants: list[dict]) -> bool:
        if actor.unrestricted or scope_allows_tenant_global(actor):
            return True
        for grant in grants:
            organization_id = grant["scope_organization_id"]
            store_id = grant["scope_store_id"]
            department_id = grant["scope_department_id"]
            if grant["scope_type"] == "tenant":
                if scope_allows_tenant_global(actor):
                    return True
                continue
            if department_id and scope_allows_department_manage(
                actor, organization_id, store_id, department_id,
            ):
                return True
            if store_id and scope_allows_store_manage(actor, organization_id, store_id):
                return True
            if not store_id and scope_allows_organization_manage(actor, organization_id):
                return True
        return False

    def _bundle(
        self, repository: MemberGrantRepository, member: dict, actor: ActorContext, now: datetime,
    ) -> GrantBundle:
        grants = [
            MemberGrant(
                id=row["id"], member_id=row["member_id"],
                role=RoleSummary(
                    id=row["role_id"], code=row["role_code"], name=row["role_name"],
                    surface="tenant_template" if row["role_code"] == "tenant_admin" else "tenant_custom",
                    version=row["role_version"],
                ),
                scope_type=row["scope_type"],
                organization_id=row["scope_organization_id"], store_id=row["scope_store_id"],
                department_id=row["scope_department_id"],
                starts_at=utc(row["valid_from"]), ends_at=utc(row["valid_until"]),
                basis=row["basis"] or "", status=grant_status(row, now),
                revoke_reason=row["revoked_reason"], version=row["role_version"],
            )
            for row in repository.grants(member["tenant_id"], member["id"])
        ]
        can_manage = GRANT_MANAGE in actor.actions
        return GrantBundle(
            member_id=member["id"], grant_revision=member["grant_revision"], grants=grants,
            permissions=GrantPermissions(
                can_append=can_manage, can_replace=can_manage, can_revoke=can_manage,
                can_check_effective="access.effective.check" in actor.actions,
            ),
        )

    def _replay(
        self, connection, actor: ActorContext, tenant_id: str, key: str | None,
        operation: str, digest: bytes, now: datetime,
    ) -> GrantBundle | None:
        if not key:
            return None
        record = TenantOperationsRepository(connection).begin_idempotency(
            str(uuid4()), tenant_id, actor.actor_type, actor.member_id, actor.account_id,
            key, operation, digest, now,
        )
        if record["status"] != "completed":
            return None
        if record["operation"] != operation or record["request_digest"] != digest:
            raise AccessError(409, "IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_CONFLICT")
        body = record["response_body"]
        return GrantBundle.model_validate(json.loads(body) if isinstance(body, str) else body)

    def _complete(
        self, connection, actor: ActorContext, tenant_id: str, key: str | None,
        operation: str, status: int, body: GrantBundle, now: datetime,
    ) -> None:
        if not key:
            return
        repository = TenantOperationsRepository(connection)
        record = repository.idempotency_record(
            tenant_id, actor.actor_type, actor.member_id or actor.account_id, key,
        )
        if record:
            repository.complete_idempotency(
                record["id"], status, body.model_dump(mode="json", by_alias=True), now,
            )

    def _is_global_admin_effective(self, grants: list[dict], at: datetime) -> bool:
        return any(
            row["role_code"] == "tenant_admin" and row["scope_type"] == "tenant"
            and row["status"] == "active" and row["valid_from"] <= at < row["valid_until"]
            for row in grants
        )

    def _would_remove_last_admin(
        self, repository: MemberGrantRepository, tenant_id: str, member_id: str,
        target: dict, grants: list[dict], now: datetime,
    ) -> bool:
        if (
            target["role_code"] != "tenant_admin" or target["scope_type"] != "tenant"
            or target["status"] != "active" or target["valid_from"] > now or target["valid_until"] <= now
        ):
            return False
        remaining_global = any(
            row["id"] != target["id"] and row["role_code"] == "tenant_admin"
            and row["scope_type"] == "tenant" and row["status"] == "active"
            and row["valid_from"] <= now < row["valid_until"]
            for row in grants
        )
        return not remaining_global and repository.count_other_tenant_admins(
            tenant_id, member_id, now,
        ) == 0

    def _audit(
        self, connection, request_id: str, actor: ActorContext, action: str, target_id: str,
        tenant_id: str, outcome: str, now: datetime, *, reason: str | None = None,
        before: dict | None = None, after: dict | None = None,
        role_versions: list[int] | None = None,
        authorization_snapshot: dict | None = None,
    ) -> None:
        TenantAuthRepository(connection).audit(
            request_id, actor.actor_type, actor.member_id, actor.account_id, tenant_id,
            action, "member_grant", target_id, outcome, now, reason=reason[:500] if reason else None,
            before=before, after=after, role_versions=role_versions,
            authorization_snapshot=authorization_snapshot,
        )

    def _record_rejection(
        self, actor: ActorContext | None, request_id: str, action: str, member_id: str,
        tenant_id: str, platform: bool, error: AccessError,
    ) -> None:
        if actor is None:
            return
        record_failure(
            self._database, request_id=request_id, action=action, target_type="tenant_member",
            target_id=member_id, outcome="denied" if error.status in {403, 404} else "rejected",
            reason=error.code, tenant_id=None if error.status == 404 else tenant_id,
            actor_member_id=actor.member_id, actor_account_id=actor.account_id,
        )


def _request_digest(
    tenant_id: str, member_id: str, operation: str, body: dict,
    *, grant_id: str | None = None,
) -> bytes:
    return hashlib.sha256(
        json.dumps({
            "tenantId": tenant_id, "memberId": member_id, "operation": operation,
            "grantId": grant_id, "body": body,
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).digest()

def _grant_role_versions(bundle: GrantBundle) -> list[int]:
    return sorted({grant.role.version for grant in bundle.grants})


def _grant_snapshot(bundle: GrantBundle) -> dict:
    return {
        "memberId": str(bundle.member_id),
        "grantRevision": bundle.grant_revision,
        "grants": [
            {
                "grantId": str(grant.id),
                "roleId": str(grant.role.id),
                "roleVersion": grant.role.version,
                "scopeType": grant.scope_type,
                "organizationId": str(grant.organization_id) if grant.organization_id else None,
                "storeId": str(grant.store_id) if grant.store_id else None,
                "departmentId": str(grant.department_id) if grant.department_id else None,
                "startsAt": grant.starts_at.isoformat(),
                "endsAt": grant.ends_at.isoformat(),
                "status": grant.status,
            }
            for grant in bundle.grants
        ],
    }
