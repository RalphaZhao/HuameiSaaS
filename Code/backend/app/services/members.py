import hashlib
import json
import secrets
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pymysql

from app.config import Settings
from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.models.access import (
    InvitationView,
    MemberCreate,
    MemberCreateResult,
    MemberInvitationRenew,
    MemberList,
    MemberScopeReplace,
    MemberStatusChange,
    MemberUpdate,
    MemberView,
    VisibleScope,
)
from app.services.access import (
    AccessError,
    ActorContext,
    INVITATION_LIFETIME,
    audit_success,
    now_utc,
    record_failure,
    require_action,
    scope_allows_department,
    scope_allows_department_manage,
    scope_allows_organization,
    scope_allows_organization_manage,
    scope_allows_store,
    scope_allows_store_manage,
    scope_allows_tenant_global,
    utc,
)
from app.services.actors import resolve_platform_actor, resolve_tenant_actor
from app.services.invitation_delivery import ControlledInvitationDelivery, InvitationOutboxCipher
from app.services.invitation_outbox import InvitationOutboxService
from app.services.tenancy_rules import (
    TENANT_MEMBER_CREATE,
    TENANT_MEMBER_INVITATION,
    TENANT_MEMBER_READ,
    TENANT_MEMBER_SCOPE,
    TENANT_MEMBER_STATUS,
    TENANT_MEMBER_UPDATE,
    normalize_code,
    normalize_username,
)


class MemberService:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._delivery = ControlledInvitationDelivery(settings)
        self._outbox = InvitationOutboxService(database, settings)
        self._outbox_cipher = InvitationOutboxCipher(settings)

    def list_members(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        query: str, status: str | None, page: int, page_size: int,
    ) -> MemberList:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_MEMBER_READ)
            repository = TenantOperationsRepository(connection)
            rows = repository.list_members(tenant_id, query.strip(), status)
            allowed = []
            for row in rows:
                scopes = self._scope_models(repository.member_scopes(tenant_id, row["id"], now_utc()))
                if self._member_visible(actor, scopes):
                    allowed.append((row, scopes))
            paged = allowed[(page - 1) * page_size:page * page_size]
            return MemberList(
                items=[_member_view(row, scopes) for row, scopes in paged],
                total=len(allowed), page=page, page_size=page_size,
            )

    def member_detail(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool, request_id: str,
    ) -> MemberView:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_MEMBER_READ)
            repository = TenantOperationsRepository(connection)
            row = repository.find_member(tenant_id, member_id)
            scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now_utc()))
            if row is None or not self._member_visible(actor, scopes):
                raise _not_found()
            return _member_view(row, scopes)

    def create_member(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        idempotency_key: str, data: MemberCreate,
    ) -> tuple[MemberCreateResult, bool]:
        digest = _digest(data.model_dump(mode="json", by_alias=True))
        actor = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_MEMBER_CREATE)
                repository = TenantOperationsRepository(connection)
                record = repository.begin_idempotency(
                    str(uuid4()), tenant_id, actor.actor_type, actor.member_id, actor.account_id,
                    idempotency_key, "tenant.member.create", digest, now_utc(),
                )
                if record["status"] == "completed":
                    if record["operation"] != "tenant.member.create" or record["request_digest"] != digest:
                        raise AccessError(409, "IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_CONFLICT")
                    replay = MemberCreateResult.model_validate(_json(record["response_body"]))
                    current = repository.find_member(tenant_id, str(replay.member.id))
                    current_scopes = self._scope_models(
                        repository.member_scopes(tenant_id, str(replay.member.id), now_utc()),
                    )
                    return MemberCreateResult(
                        member=_member_view(current, current_scopes), invitation=_invitation(current),
                    ), True
                    if record["operation"] != "tenant.member.create" or record["request_digest"] != digest:
                        raise AccessError(409, "IDEMPOTENCY_CONFLICT", "幂等键已用于不同请求")
                    return MemberCreateResult.model_validate(_json(record["response_body"])), True
                if record["operation"] != "tenant.member.create" or record["request_digest"] != digest:
                    raise AccessError(409, "IDEMPOTENCY_CONFLICT", "幂等键已用于不同请求")
                role = repository.role_exists(tenant_id, str(data.role_id))
                if role is None:
                    raise _not_found()
                self._validate_assignment(
                    actor, repository, tenant_id, str(data.role_id), data.scope_type,
                    str(data.organization_id) if data.organization_id else None,
                    str(data.store_id) if data.store_id else None,
                    str(data.department_id) if data.department_id else None,
                )
                now = now_utc()
                tenant_window = repository.tenant_access_window(tenant_id)
                if tenant_window is None:
                    raise _not_found()
                valid_until = _grant_until(data.valid_until, tenant_window["valid_until"], now)
                member_id, invitation_id, token_value = str(uuid4()), str(uuid4()), secrets.token_urlsafe(32)
                username = normalize_username(data.username)
                provider = self._delivery.provider_name
                invitation_expires_at = now + INVITATION_LIFETIME
                repository.create_member(
                    member_id, tenant_id, username, data.display_name.strip(), data.contact.strip(), now,
                )
                repository.create_grant(
                    str(uuid4()), tenant_id, member_id, str(data.role_id),
                    str(data.organization_id) if data.organization_id else None,
                    str(data.store_id) if data.store_id else None,
                    str(data.department_id) if data.department_id else None,
                    valid_until, actor.actor_id, now, scope_type=data.scope_type,
                )
                repository.create_invitation(
                    invitation_id, tenant_id, member_id, _digest(token_value),
                    invitation_expires_at, now,
                )
                repository.upsert_invitation_outbox(
                    str(uuid4()), tenant_id, invitation_id, provider,
                    self._outbox_cipher.encrypt(token_value), now,
                )
                row = repository.find_member(tenant_id, member_id)
                scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now))
                result = MemberCreateResult(
                    member=_member_view(row, scopes), invitation=_invitation(row),
                )
                audit_success(
                    connection, request_id=request_id, action=TENANT_MEMBER_CREATE,
                    target_type="tenant_member", target_id=member_id, tenant_id=tenant_id, now=now,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    after=result.model_dump(mode="json", by_alias=True),
                )
                repository.complete_idempotency(
                    record["id"], 201, result.model_dump(mode="json", by_alias=True), now,
                )
            self._outbox.attempt(
                tenant_id, invitation_id, request_id,
                actor_member_id=actor.member_id, actor_account_id=actor.account_id,
            )
            with self._database.transaction() as connection:
                repository = TenantOperationsRepository(connection)
                current = repository.find_member(tenant_id, member_id)
                current_scopes = self._scope_models(
                    repository.member_scopes(tenant_id, member_id, now_utc()),
                )
                return MemberCreateResult(
                    member=_member_view(current, current_scopes), invitation=_invitation(current),
                ), False
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_MEMBER_CREATE,
                    target_type="tenant_member", target_id=str(data.username),
                    outcome="denied" if error.status in {403, 404} else "conflict",
                    reason=error.code, tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_MEMBER_CREATE,
                    target_type="tenant_member", target_id=str(data.username), outcome="failed",
                    reason="MEMBER_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "MEMBER_CONFLICT", "成员账号已存在") from None
            raise

    def update_member(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        request_id: str, data: MemberUpdate,
    ) -> MemberView:
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_MEMBER_UPDATE)
                repository = TenantOperationsRepository(connection)
                row = repository.find_member(tenant_id, member_id, for_update=True)
                scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now_utc()))
                if row is None or not self._member_visible(actor, scopes):
                    raise _not_found()
                before = _member_view(row, scopes).model_dump(mode="json", by_alias=True)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "成员资料已被更新")
                now = now_utc()
                repository.update_member(
                    tenant_id, member_id, data.display_name.strip(), data.contact.strip(), now,
                )
                updated = repository.find_member(tenant_id, member_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_MEMBER_UPDATE,
                    target_type="tenant_member", target_id=member_id, tenant_id=tenant_id, now=now,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    before=before, after=_member_view(updated, scopes).model_dump(mode="json", by_alias=True),
                )
                return _member_view(updated, scopes)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_MEMBER_UPDATE,
                    target_type="tenant_member", target_id=member_id,
                    outcome="denied" if error.status == 404 else "conflict", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise

    def change_member_status(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        request_id: str, data: MemberStatusChange,
    ) -> MemberView:
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform, touch=False)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_MEMBER_STATUS)
                repository = TenantOperationsRepository(connection)
                if repository.lock_tenant(tenant_id) is None:
                    raise _not_found()
                self._revalidate_and_touch_actor(
                    TenantAuthRepository(connection), actor, now_utc(),
                )
                row = repository.find_member(tenant_id, member_id, for_update=True)
                scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now_utc()))
                if row is None or not self._member_visible(actor, scopes):
                    raise _not_found()
                before = _member_view(row, scopes).model_dump(mode="json", by_alias=True)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "成员资料已被更新")
                if row["status"] == "invited" and data.status == "active":
                    raise AccessError(409, "INVITATION_REQUIRED", "受邀成员必须通过邀请激活")
                now = now_utc()
                roles = repository.member_active_role_codes(tenant_id, member_id, now)
                if data.status == "disabled" and "tenant_admin" in roles:
                    if repository.count_other_admins(tenant_id, member_id, now) == 0:
                        raise AccessError(409, "LAST_ADMIN_PROTECTED", "不能停用最后一位租户管理员")
                repository.set_member_status(tenant_id, member_id, data.status, now)
                if data.status == "disabled":
                    TenantAuthRepository(connection).revoke_member_sessions(tenant_id, member_id, now)
                updated = repository.find_member(tenant_id, member_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_MEMBER_STATUS,
                    target_type="tenant_member", target_id=member_id, tenant_id=tenant_id, now=now,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    reason=data.reason, before=before,
                    after=_member_view(updated, scopes).model_dump(mode="json", by_alias=True),
                )
                return _member_view(updated, scopes)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_MEMBER_STATUS,
                    target_type="tenant_member", target_id=member_id,
                    outcome="denied" if error.status == 404 else "rejected", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise

    def renew_invitation(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        request_id: str, data: MemberInvitationRenew,
    ) -> MemberCreateResult:
        actor = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_MEMBER_INVITATION)
                repository = TenantOperationsRepository(connection)
                row = repository.find_member(tenant_id, member_id, for_update=True)
                scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now_utc()))
                if row is None or not self._member_visible(actor, scopes):
                    raise _not_found()
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "成员资料已被更新")
                if row["status"] != "invited":
                    raise AccessError(409, "INVALID_MEMBER_STATUS", "仅待激活成员可以续期邀请")
                invitation_id = repository.latest_invitation_id(tenant_id, member_id)
                if invitation_id is None:
                    raise _not_found()
                now = now_utc()
                token_value = secrets.token_urlsafe(32)
                provider = data.delivery_provider or self._delivery.provider_name
                invitation_expires_at = now + INVITATION_LIFETIME
                repository.renew_invitation(
                    invitation_id, _digest(token_value), invitation_expires_at, now,
                )
                repository.upsert_invitation_outbox(
                    str(uuid4()), tenant_id, invitation_id, provider,
                    self._outbox_cipher.encrypt(token_value), now,
                )
                repository.bump_member_version(tenant_id, member_id, now)
                updated = repository.find_member(tenant_id, member_id)
                updated_scopes = self._scope_models(
                    repository.member_scopes(tenant_id, member_id, now),
                )
                result = MemberCreateResult(
                    member=_member_view(updated, updated_scopes), invitation=_invitation(updated),
                )
                audit_success(
                    connection, request_id=request_id, action=TENANT_MEMBER_INVITATION,
                    target_type="tenant_invitation", target_id=invitation_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    reason="RENEW",
                )
            self._outbox.attempt(
                tenant_id, invitation_id, request_id,
                actor_member_id=actor.member_id, actor_account_id=actor.account_id,
            )
            with self._database.transaction() as connection:
                repository = TenantOperationsRepository(connection)
                current = repository.find_member(tenant_id, member_id)
                current_scopes = self._scope_models(
                    repository.member_scopes(tenant_id, member_id, now_utc()),
                )
                return MemberCreateResult(
                    member=_member_view(current, current_scopes), invitation=_invitation(current),
                )
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_MEMBER_INVITATION,
                    target_type="tenant_member", target_id=member_id,
                    outcome="denied" if error.status == 404 else "rejected", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise

    def replace_scope(
        self, tenant_id: str, member_id: str, token: str | None, *, platform: bool,
        request_id: str, data: MemberScopeReplace,
    ) -> MemberView:
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform, touch=False)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_MEMBER_SCOPE)
                repository = TenantOperationsRepository(connection)
                if repository.lock_tenant(tenant_id) is None:
                    raise _not_found()
                self._revalidate_and_touch_actor(
                    TenantAuthRepository(connection), actor, now_utc(),
                )
                row = repository.find_member(tenant_id, member_id, for_update=True)
                scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now_utc()))
                if row is None or not self._member_visible(actor, scopes):
                    raise _not_found()
                before = _member_view(row, scopes).model_dump(mode="json", by_alias=True)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "成员资料已被更新")
                role = repository.role_exists(tenant_id, str(data.role_id))
                if role is None:
                    raise _not_found()
                self._validate_assignment(
                    actor, repository, tenant_id, str(data.role_id), data.scope_type,
                    str(data.organization_id) if data.organization_id else None,
                    str(data.store_id) if data.store_id else None,
                    str(data.department_id) if data.department_id else None,
                )
                now = now_utc()
                current_admin_grants = repository.active_admin_grants(tenant_id, member_id, now)
                new_admin = role["code"] == "tenant_admin"
                tenant_window = repository.tenant_access_window(tenant_id)
                valid_until = _grant_until(data.valid_until, tenant_window["valid_until"], now)
                new_grant = {
                    "scope_type": data.scope_type,
                    "scope_organization_id": str(data.organization_id) if data.organization_id else None,
                    "scope_store_id": str(data.store_id) if data.store_id else None,
                    "scope_department_id": str(data.department_id) if data.department_id else None,
                }
                reduced = bool(current_admin_grants) and (
                    not new_admin or not all(
                        _grant_covers(
                            new_grant, grant["scope_organization_id"],
                            str(grant["scope_store_id"]) if grant["scope_store_id"] else None,
                            str(grant["scope_department_id"]) if grant["scope_department_id"] else None,
                        ) and valid_until >= grant["valid_until"]
                        for grant in current_admin_grants
                    )
                )
                if reduced and repository.count_other_admins(tenant_id, member_id, now) == 0:
                    raise AccessError(409, "LAST_ADMIN_PROTECTED", "不能缩窄或移除最后一位租户管理员")
                repository.replace_grant(
                    str(uuid4()), tenant_id, member_id, str(data.role_id),
                    str(data.organization_id) if data.organization_id else None,
                    str(data.store_id) if data.store_id else None,
                    str(data.department_id) if data.department_id else None,
                    valid_until, now, scope_type=data.scope_type,
                )
                repository.bump_member_version(tenant_id, member_id, now)
                updated = repository.find_member(tenant_id, member_id)
                updated_scopes = self._scope_models(repository.member_scopes(tenant_id, member_id, now))
                audit_success(
                    connection, request_id=request_id, action=TENANT_MEMBER_SCOPE,
                    target_type="tenant_member", target_id=member_id, tenant_id=tenant_id, now=now,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    before=before,
                    after=_member_view(updated, updated_scopes).model_dump(mode="json", by_alias=True),
                )
                return _member_view(updated, updated_scopes)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_MEMBER_SCOPE,
                    target_type="tenant_member", target_id=member_id,
                    outcome="denied" if error.status == 404 else "rejected", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise

    def _revalidate_and_touch_actor(
        self, repository: TenantAuthRepository, actor: ActorContext, now: datetime,
    ) -> None:
        if not actor.member_id:
            return
        member = repository.find_session_member(actor.tenant_id, actor.member_id)
        if member is None:
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
        if actor.session_id:
            session = repository.find_owned_session(
                actor.tenant_id, actor.member_id, actor.session_id,
            )
            if session is not None and session["auth_epoch"] != member["auth_epoch"]:
                raise AccessError(401, "AUTH_EPOCH_STALE", "登录状态已失效，请重新登录")
            if member["status"] != "active":
                raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
            if (
                session is None or session["revoked_at"] is not None
                or session["expires_at"] <= now
            ):
                raise AccessError(401, "UNAUTHENTICATED", "请重新登录")
            repository.touch_session(actor.session_id, now)
        elif member["status"] != "active":
            raise AccessError(401, "UNAUTHENTICATED", "请重新登录")

    def _actor(
        self, connection, token: str | None, tenant_id: str, platform: bool, *, touch: bool = True,
    ) -> ActorContext:
        if platform:
            return resolve_platform_actor(connection, token, tenant_id)
        return resolve_tenant_actor(TenantAuthRepository(connection), token, touch=touch)

    def _validate_assignment(
        self, actor: ActorContext, repository: TenantOperationsRepository, tenant_id: str,
        role_id: str, scope_type: str, organization_id: str | None,
        store_id: str | None, department_id: str | None,
    ) -> None:
        role_actions = repository.role_actions(tenant_id, role_id)
        if role_actions - set(actor.actions):
            raise AccessError(403, "SCOPE_EXPANSION_DENIED", "Scope expansion denied")
        if scope_type == "tenant":
            if not scope_allows_tenant_global(actor):
                raise AccessError(403, "SCOPE_EXPANSION_DENIED", "Scope expansion denied")
            return
        if organization_id is None or not repository.scope_chain_valid(
            tenant_id, organization_id, store_id, department_id,
        ):
            raise _not_found()
        if actor.unrestricted:
            return
        if department_id:
            allowed = scope_allows_department_manage(actor, organization_id, store_id, department_id)
        elif store_id:
            allowed = scope_allows_store_manage(actor, organization_id, store_id)
        else:
            allowed = scope_allows_organization_manage(actor, organization_id)
        if not allowed:
            raise AccessError(403, "SCOPE_EXPANSION_DENIED", "Scope expansion denied")

    def _member_visible(self, actor: ActorContext, scopes: list[VisibleScope]) -> bool:
        if actor.unrestricted:
            return True
        for scope in scopes:
            if scope.scope_type == "tenant":
                if scope_allows_tenant_global(actor):
                    return True
                continue
            organization_id, store_id, department_id = (
                str(scope.organization_id),
                str(scope.store_id) if scope.store_id else None,
                str(scope.department_id) if scope.department_id else None,
            )
            if department_id and scope_allows_department(actor, organization_id, store_id, department_id):
                return True
            if store_id and scope_allows_store(actor, organization_id, store_id):
                return True
            if not store_id and scope_allows_organization(actor, organization_id):
                return True
        return False

    @staticmethod
    def _scope_models(rows: list[dict]) -> list[VisibleScope]:
        return [
            VisibleScope(
                role_id=row.get("role_id"), role_name=row.get("role_name"),
                role_version=row.get("role_version"), status=row.get("status"),
                scope_type=row.get("scope_type", "organization"),
                organization_id=row["scope_organization_id"], store_id=row["scope_store_id"],
                department_id=row["scope_department_id"],
            )
            for row in rows
        ]


def _member_view(row: dict, scopes: list[VisibleScope]) -> MemberView:
    return MemberView(
        id=row["id"], tenant_id=row["tenant_id"], username=row["username"],
        display_name=row["display_name"], contact=row["contact"], status=row["status"],
        version=row["version"], is_initial_admin=bool(row.get("is_initial_admin", False)),
        invitation=_invitation(row), scopes=scopes,
    )


def _invitation(row: dict) -> InvitationView | None:
    if row.get("invitation_id") is None:
        return None
    return InvitationView(
        id=row["invitation_id"], status=row["invitation_status"],
        expires_at=utc(row["invitation_expires_at"]), delivered_at=utc(row["delivered_at"]),
        delivery_provider=row["delivery_provider"],
    )


def _grant_covers(
    grant: dict, organization_id: str | None, store_id: str | None, department_id: str | None,
) -> bool:
    if grant.get("scope_type") == "tenant":
        return True
    if organization_id is None or str(grant["scope_organization_id"]) != organization_id:
        return False
    grant_store = str(grant["scope_store_id"]) if grant["scope_store_id"] else None
    grant_department = str(grant["scope_department_id"]) if grant["scope_department_id"] else None
    if grant_store is None:
        return True
    if store_id is None or grant_store != store_id:
        return False
    return grant_department is None or grant_department == department_id


def _grant_until(requested, tenant_until, now: datetime) -> datetime:
    if requested is not None:
        return max(datetime.combine(requested, time.max), now + timedelta(seconds=1))
    return max(datetime.combine(tenant_until, time.max), now + timedelta(seconds=1))


def _digest(value: str | dict) -> bytes:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") if isinstance(value, dict) else value.encode("utf-8")
    return hashlib.sha256(encoded).digest()


def _json(value) -> dict:
    return json.loads(value) if isinstance(value, str) else value


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
