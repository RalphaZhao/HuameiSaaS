import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from app.database import Database
from app.database.access_governance import PLATFORM_BUILT_INS, TENANT_BUILT_INS, AccessGovernanceRepository
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.access import VisibleScope
from app.models.governance import (
    ActionList,
    PermissionAction,
    Role,
    RoleList,
    RoleMember,
    RoleMemberList,
    RolePermissions,
    RolePreview,
    RolePreviewRequest,
    RoleStatusChange,
    RoleVersion,
    RoleVersionList,
    RoleWriteInput,
)
from app.services.access import AccessError, now_utc, record_failure, utc
from app.services.auth import AuthService
from app.services.tenant_auth import TenantAuthService


ROLE_READ = "access.role.read"
ROLE_MANAGE = "access.role.manage"
ACTION_READ = "access.action.read"
PREVIEW_LIFETIME = timedelta(minutes=10)


@dataclass(frozen=True)
class GovernanceActor:
    actor_type: str
    account_id: str | None
    member_id: str | None
    tenant_id: str | None
    session_id: str
    actions: frozenset[str]
    display_name: str
    scopes: tuple[VisibleScope, ...] = ()
    unrestricted: bool = False


class AccessGovernanceService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def actions(self, surface: str, platform_token: str | None, tenant_token: str | None) -> ActionList:
        with self._database.transaction() as connection:
            self._actor(connection, surface, platform_token, tenant_token, ACTION_READ)
            rows = AccessGovernanceRepository(connection).actions(surface)
            action_surface = "platform" if surface == "platform" else "tenant_template"
            return ActionList(items=[_action(row, action_surface) for row in rows])

    def list_roles(
        self, surface: str, platform_token: str | None, tenant_token: str | None, *,
        query: str, status: str | None, tenant_id: str | None, page: int, page_size: int,
    ) -> RoleList:
        with self._database.transaction() as connection:
            actor, now = self._actor(connection, surface, platform_token, tenant_token, ROLE_READ)
            repository = AccessGovernanceRepository(connection)
            if surface == "platform":
                if actor.actor_type != "platform":
                    raise _not_found()
                tenant_id = None
                rows = repository.roles("platform", None, query.strip(), status, now)
            else:
                all_tenants, tenant_ids = self._tenant_selection(connection, actor, tenant_id, now)
                rows = repository.roles(
                    surface, None if all_tenants else tenant_ids, query.strip(), status, now,
                )
                for row in rows:
                    row["affected_member_count"] = self._affected_count(
                        connection, actor, row["tenant_id"], row["id"], now,
                    )
            offset = (page - 1) * page_size
            return RoleList(
                items=[_role(row, row["surface"]) for row in rows[offset:offset + page_size]],
                total=len(rows), page=page, page_size=page_size,
                permissions=RolePermissions(
                    can_create=ROLE_MANAGE in actor.actions, can_edit=ROLE_MANAGE in actor.actions,
                    can_disable=ROLE_MANAGE in actor.actions, can_preview=ROLE_MANAGE in actor.actions,
                ),
            )

    def detail(
        self, role_id: str, platform_token: str | None, tenant_token: str | None,
    ) -> Role:
        with self._database.transaction() as connection:
            identity = self._authenticate(connection, platform_token, tenant_token)
            repository = AccessGovernanceRepository(connection)
            row = repository.find_role(role_id, identity[4])
            if row is None:
                raise _not_found()
            actor, now = self._actor_for_role(connection, identity, row, ROLE_READ)
            if row["tenant_id"]:
                row["affected_member_count"] = self._affected_count(
                    connection, actor, row["tenant_id"], role_id, now,
                )
            return _role(row, row["surface"])

    def preview(
        self, role_id: str | None, platform_token: str | None, tenant_token: str | None,
        request_id: str, data: RolePreviewRequest,
    ) -> RolePreview:
        actor = None
        try:
            with self._database.transaction() as connection:
                identity = self._authenticate(connection, platform_token, tenant_token)
                repository = AccessGovernanceRepository(connection)
                role = repository.find_role(role_id, identity[4], for_update=True) if role_id else None
                if role_id and role is None:
                    raise _not_found()
                if role:
                    actor, now = self._actor_for_role(connection, identity, role, ROLE_MANAGE)
                    requested_tenant = str(data.tenant_id) if data.tenant_id else None
                    if role["surface"] != data.surface or role["tenant_id"] != requested_tenant:
                        raise _not_found()
                    if role["version"] != data.version:
                        raise AccessError(409, "VERSION_CONFLICT", "角色版本已变化，请重新预览")
                    affected = self._affected_count(
                        connection, actor, role["tenant_id"], role_id, now,
                    ) if role["tenant_id"] else role["affected_member_count"]
                    current_codes = set(role["action_codes"])
                else:
                    actor, now = self._actor(
                        connection, data.surface, platform_token, tenant_token, ROLE_MANAGE,
                    )
                    if data.role_id is not None or data.version != 0:
                        raise AccessError(428, "PREVIEW_REQUIRED", "请基于新建角色草稿生成预览")
                    tenant_id = str(data.tenant_id) if data.tenant_id else None
                    self._check_target_tenant(connection, actor, tenant_id, data.surface, now)
                    if repository.role_code_exists(data.surface, tenant_id, data.code):
                        raise AccessError(409, "ROLE_CONFLICT", "角色编码已存在")
                    affected = 0
                    current_codes = set()
                requested_codes = sorted(set(data.action_codes))
                action_rows = repository.action_rows(requested_codes)
                if len(action_rows) != len(requested_codes):
                    raise AccessError(404, "ACTION_NOT_FOUND", "动作不存在或不可用")
                self._validate_action_grant(actor, action_rows)
                added = [row for row in action_rows if row["code"] not in current_codes]
                removed_codes = current_codes - set(requested_codes)
                removed = repository.action_rows(sorted(removed_codes))
                token = secrets.token_urlsafe(32)
                expires_at = now + PREVIEW_LIFETIME
                repository.insert_preview(
                    str(uuid4()), _digest(token), actor.actor_type, actor.account_id,
                    actor.member_id, actor.session_id,
                    str(data.tenant_id) if data.tenant_id else None,
                    role_id, data.surface, data.version, _draft_digest(data), expires_at, now,
                )
                return RolePreview(
                    preview_token=token, expires_at=utc(expires_at), role_version=data.version,
                    next_version=data.version + 1 if role_id else 1,
                    affected_member_count=affected,
                    added_actions=[_action(row, _role_action_surface(data.surface)) for row in added],
                    removed_actions=[_action(row, _role_action_surface(data.surface)) for row in removed],
                    added_high_risk_actions=[
                        _action(row, _role_action_surface(data.surface))
                        for row in added if row["is_high_risk"]
                    ],
                )
        except AccessError as error:
            self._record_rejection(actor, request_id, "access.role.preview", role_id or "new", error)
            raise

    def save(
        self, role_id: str | None, platform_token: str | None, tenant_token: str | None,
        request_id: str, data: RoleWriteInput,
    ) -> Role:
        actor = None
        try:
            with self._database.transaction() as connection:
                identity = self._authenticate(connection, platform_token, tenant_token)
                repository = AccessGovernanceRepository(connection)
                role = repository.find_role(role_id, identity[4], for_update=True) if role_id else None
                if role_id and role is None:
                    raise _not_found()
                if role:
                    actor, now = self._actor_for_role(connection, identity, role, ROLE_MANAGE)
                    requested_tenant = str(data.tenant_id) if data.tenant_id else None
                    if role["surface"] != data.surface or role["tenant_id"] != requested_tenant:
                        raise _not_found()
                else:
                    actor, now = self._actor(
                        connection, data.surface, platform_token, tenant_token, ROLE_MANAGE,
                    )
                if not data.preview_token:
                    raise AccessError(428, "PREVIEW_REQUIRED", "保存前必须生成并确认角色差异预览")
                preview = repository.find_preview(_digest(data.preview_token), for_update=True)
                self._validate_preview(preview, role_id, actor, data, now)
                if role:
                    if role["version"] != data.version:
                        raise AccessError(409, "VERSION_CONFLICT", "角色版本已变化")
                    role_type = role["role_type"]
                    tenant_id = role["tenant_id"]
                    surface = role["surface"]
                    if _built_in(role) and (
                        data.code != role["code"]
                        or set(role["action_codes"]) != set(data.action_codes)
                    ):
                        raise AccessError(409, "BUILT_IN_ROLE_PROTECTED", "内置角色的编码和动作集合不可修改")
                    if repository.role_code_exists(surface, tenant_id, data.code, exclude_id=role_id):
                        raise AccessError(409, "ROLE_CONFLICT", "角色编码已存在")
                    before = _role(role, surface).model_dump(mode="json", by_alias=True)
                else:
                    if data.version != 0:
                        raise AccessError(409, "VERSION_CONFLICT", "新角色版本必须为 0")
                    role_type = "platform" if data.surface == "platform" else "tenant"
                    tenant_id = str(data.tenant_id) if data.tenant_id else None
                    surface = data.surface
                    self._check_target_tenant(connection, actor, tenant_id, surface, now)
                    if repository.role_code_exists(surface, tenant_id, data.code):
                        raise AccessError(409, "ROLE_CONFLICT", "角色编码已存在")
                    before = None
                action_rows = repository.action_rows(sorted(set(data.action_codes)))
                if len(action_rows) != len(set(data.action_codes)):
                    raise AccessError(404, "ACTION_NOT_FOUND", "动作不存在或不可用")
                self._validate_action_grant(actor, action_rows)
                new_role_id = role_id or str(uuid4())
                if role:
                    repository.update_role(
                        role_type, tenant_id, new_role_id, data.code, data.name, data.description, now,
                    )
                    version = data.version + 1
                else:
                    repository.create_role(
                        new_role_id, data.code, data.name, data.description, surface,
                        tenant_id, actor.account_id or actor.member_id or "", now,
                    )
                    version = 1
                repository.replace_role_actions(role_type, tenant_id, new_role_id, action_rows)
                snapshot_status = role["status"] if role else "active"
                repository.snapshot_role(
                    role_type, tenant_id, new_role_id, surface, data.code, data.name,
                    data.description, snapshot_status, version, action_rows,
                    actor.account_id or actor.member_id or "", now,
                )
                repository.sync_current_role_version(role_type, tenant_id, new_role_id, version)
                repository.use_preview(preview["id"], now)
                current = repository.find_role(new_role_id, now)
                if current["tenant_id"]:
                    current["affected_member_count"] = self._affected_count(
                        connection, actor, current["tenant_id"], new_role_id, now,
                    )
                result = _role(current, surface)
                self._audit(
                    connection, request_id, actor, "access.role.create" if not role else "access.role.update",
                    new_role_id, tenant_id, "success", now, reason="PREVIEW_CONFIRMED",
                    before=before, after=result.model_dump(mode="json", by_alias=True),
                    role_versions=[result.version], authorization_snapshot=_role_snapshot(result),
                )
                return result
        except AccessError as error:
            self._record_rejection(
                actor, request_id,
                "access.role.create" if role_id is None else "access.role.update",
                role_id or "new", error,
            )
            raise

    def change_status(
        self, role_id: str, platform_token: str | None, tenant_token: str | None,
        request_id: str, data: RoleStatusChange,
    ) -> Role:
        actor = None
        try:
            with self._database.transaction() as connection:
                identity = self._authenticate(connection, platform_token, tenant_token)
                repository = AccessGovernanceRepository(connection)
                role = repository.find_role(role_id, identity[4], for_update=True)
                if role is None:
                    raise _not_found()
                actor, now = self._actor_for_role(connection, identity, role, ROLE_MANAGE)
                if _built_in(role):
                    raise AccessError(409, "BUILT_IN_ROLE_PROTECTED", "内置角色不能通过此接口停用")
                if role["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "角色版本已变化")
                before = _role(role, role["surface"]).model_dump(mode="json", by_alias=True)
                role_type = role["role_type"]
                tenant_id = role["tenant_id"]
                repository.set_role_status(role_type, tenant_id, role_id, data.status)
                version = data.version + 1
                repository.snapshot_role(
                    role_type, tenant_id, role_id, role["surface"], role["code"], role["name"],
                    role["description"], data.status, version,
                    repository.action_rows(role["action_codes"]),
                    actor.account_id or actor.member_id or "", now,
                )
                repository.sync_current_role_version(role_type, tenant_id, role_id, version)
                current = repository.find_role(role_id, now)
                result = _role(current, current["surface"])
                self._audit(
                    connection, request_id, actor, "access.role.status", role_id, tenant_id,
                    "success", now, reason=data.reason, before=before,
                    after=result.model_dump(mode="json", by_alias=True),
                    role_versions=[result.version], authorization_snapshot=_role_snapshot(result),
                )
                return result
        except AccessError as error:
            self._record_rejection(actor, request_id, "access.role.status", role_id, error)
            raise

    def versions(
        self, role_id: str, platform_token: str | None, tenant_token: str | None,
    ) -> RoleVersionList:
        with self._database.transaction() as connection:
            identity = self._authenticate(connection, platform_token, tenant_token)
            repository = AccessGovernanceRepository(connection)
            role = repository.find_role(role_id, identity[4])
            if role is None:
                raise _not_found()
            actor, now = self._actor_for_role(connection, identity, role, ROLE_READ)
            items = [
                RoleVersion(
                    role_id=row["role_id"], version=row["version"], surface=row["surface"],
                    code=row["code"], name=row["name"], description=row["description"] or "",
                    status=row["status"], action_codes=row["action_codes"],
                    created_at=utc(row["created_at"]),
                )
                for row in repository.versions(role["role_type"], role_id)
            ]
            return RoleVersionList(items=items)

    def members(
        self, role_id: str, platform_token: str | None, tenant_token: str | None,
    ) -> RoleMemberList:
        with self._database.transaction() as connection:
            identity = self._authenticate(connection, platform_token, tenant_token)
            repository = AccessGovernanceRepository(connection)
            role = repository.find_role(role_id, identity[4])
            if role is None:
                raise _not_found()
            actor, now = self._actor_for_role(connection, identity, role, ROLE_READ)
            if role["role_type"] == "tenant":
                rows = self._tenant_role_members(
                    connection, actor, role["tenant_id"], role_id, now,
                )
            else:
                rows = repository.role_members("platform", None, role_id, now)
            return RoleMemberList(items=[RoleMember(**row) for row in rows])

    def _authenticate(
        self, connection, platform_token: str | None, tenant_token: str | None,
    ) -> tuple[str, dict | None, object | None, str, datetime]:
        if platform_token:
            account, session_id, now = AuthService.require_session(
                AuthRepository(connection), platform_token,
            )
            return "platform", account, None, session_id, now
        if tenant_token:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), tenant_token)
            return "tenant", None, context, context.session_id or "", now_utc()
        raise AccessError(401, "UNAUTHENTICATED", "请重新登录")

    def _actor_for_role(
        self, connection, identity, role: dict, action: str,
    ) -> tuple[GovernanceActor, datetime]:
        actor_type, account, context, session_id, now = identity
        if role["role_type"] == "platform":
            if actor_type != "platform":
                raise _not_found()
            actions = frozenset(PermissionRepository(connection).global_actions(account["id"], now))
            if action not in actions:
                raise _not_found()
            return GovernanceActor(
                "platform", account["id"], None, None, session_id, actions, account["display_name"],
            ), now
        tenant_id = role["tenant_id"]
        if actor_type == "tenant":
            if context.tenant_id != tenant_id or action not in context.actions:
                raise _not_found()
            return GovernanceActor(
                "tenant", None, context.member_id, context.tenant_id, session_id,
                context.actions, context.display_name, context.scopes,
            ), now
        permissions = PermissionRepository(connection)
        actions = frozenset(permissions.tenant_actions(account["id"], tenant_id, now))
        if action not in actions:
            raise _not_found()
        scopes = tuple(
            VisibleScope(
                scope_type=row["scope_type"], organization_id=row["scope_organization_id"],
                store_id=row["scope_store_id"], department_id=row["scope_department_id"],
            )
            for row in permissions.tenant_scopes(account["id"], tenant_id, now)
        )
        if not scopes:
            raise _not_found()
        return GovernanceActor(
            "platform", account["id"], None, None, session_id, actions,
            account["display_name"], scopes,
        ), now

    def _actor(
        self, connection, surface: str, platform_token: str | None, tenant_token: str | None,
        action: str,
    ) -> tuple[GovernanceActor, datetime]:
        if platform_token:
            account, session_id, now = AuthService.require_session(AuthRepository(connection), platform_token)
            permissions = PermissionRepository(connection)
            actions = (
                permissions.global_actions(account["id"], now)
                if surface == "platform" else permissions.all_tenant_actions(account["id"], now)
            )
            if action not in actions:
                raise _not_found()
            return GovernanceActor(
                "platform", account["id"], None, None, session_id, frozenset(actions),
                account["display_name"],
            ), now
        if tenant_token:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), tenant_token)
            if surface == "platform" or action not in context.actions:
                raise _not_found()
            return GovernanceActor(
                "tenant", None, context.member_id, context.tenant_id, context.session_id or "",
                context.actions, context.display_name, context.scopes,
            ), now_utc()
        raise AccessError(401, "UNAUTHENTICATED", "请重新登录")

    def _tenant_selection(
        self, connection, actor: GovernanceActor, tenant_id: str | None, now: datetime,
    ) -> tuple[bool, set[str]]:
        if actor.actor_type == "tenant":
            if tenant_id and tenant_id != actor.tenant_id:
                raise _not_found()
            return False, {actor.tenant_id}
        permissions = PermissionRepository(connection)
        all_tenants, tenant_ids = permissions.authorized_tenant_ids(actor.account_id, now)
        tenant_ids = {
            item for item in tenant_ids
            if ROLE_READ in permissions.tenant_actions(actor.account_id, item, now)
        }
        if tenant_id:
            if not all_tenants and tenant_id not in tenant_ids:
                raise _not_found()
            self._require_platform_tenant(connection, actor, tenant_id, ROLE_READ, now)
            return False, {tenant_id}
        return all_tenants, tenant_ids

    def _tenant_actor_scopes(
        self, connection, actor: GovernanceActor, tenant_id: str, now: datetime,
    ) -> tuple[VisibleScope, ...]:
        if actor.actor_type == "tenant":
            return actor.scopes
        return tuple(
            VisibleScope(
                scope_type=row["scope_type"],
                organization_id=row["scope_organization_id"],
                store_id=row["scope_store_id"],
                department_id=row["scope_department_id"],
            )
            for row in PermissionRepository(connection).tenant_scopes(
                actor.account_id, tenant_id, now,
            )
        )

    def _tenant_role_members(
        self, connection, actor: GovernanceActor, tenant_id: str, role_id: str, now: datetime,
    ) -> list[dict]:
        scopes = self._tenant_actor_scopes(connection, actor, tenant_id, now)
        visible: dict[str, dict] = {}
        for row in AccessGovernanceRepository(connection).tenant_role_member_rows(
            tenant_id, role_id, now,
        ):
            if _grant_visible(row, scopes):
                current = visible.get(row["member_id"])
                if current is None or row["role_version"] > current["role_version"]:
                    visible[row["member_id"]] = {
                        key: value for key, value in row.items()
                        if key not in {
                            "scope_type", "scope_organization_id", "scope_store_id",
                            "scope_department_id",
                        }
                    }
        return list(visible.values())

    def _affected_count(
        self, connection, actor: GovernanceActor, tenant_id: str, role_id: str, now: datetime,
    ) -> int:
        return len(self._tenant_role_members(connection, actor, tenant_id, role_id, now))

    def _check_target_tenant(
        self, connection, actor: GovernanceActor, tenant_id: str | None, surface: str,
        now: datetime,
    ) -> None:
        if surface == "platform":
            if actor.actor_type != "platform" or tenant_id is not None:
                raise _not_found()
            return
        if tenant_id is None:
            raise _not_found()
        if actor.actor_type == "tenant":
            if tenant_id != actor.tenant_id:
                raise _not_found()
        else:
            self._require_platform_tenant(connection, actor, tenant_id, ROLE_MANAGE, now)
        if not AccessGovernanceRepository(connection).tenant_exists(tenant_id):
            raise _not_found()

    def _require_access(
        self, connection, actor: GovernanceActor, role: dict, action: str, now: datetime,
    ) -> None:
        if action not in actor.actions:
            raise _not_found()
        if role["tenant_id"]:
            if actor.actor_type == "tenant":
                if role["tenant_id"] != actor.tenant_id:
                    raise _not_found()
            else:
                self._require_platform_tenant(connection, actor, role["tenant_id"], action, now)
        elif actor.actor_type != "platform":
            raise _not_found()

    def _require_platform_tenant(
        self, connection, actor: GovernanceActor, tenant_id: str, action: str, now: datetime,
    ) -> None:
        if actor.actor_type != "platform" or actor.account_id is None:
            raise _not_found()
        permissions = PermissionRepository(connection).tenant_actions(actor.account_id, tenant_id, now)
        if action not in permissions:
            raise _not_found()

    @staticmethod
    def _validate_action_grant(actor: GovernanceActor, action_rows: list[dict]) -> None:
        required = {row["code"] for row in action_rows}
        if not required <= set(actor.actions):
            raise AccessError(403, "SCOPE_EXPANSION_DENIED", "不能授予操作者自身不具备的角色动作")

    @staticmethod
    def _validate_preview(
        preview: dict | None, role_id: str | None, actor: GovernanceActor,
        data: RoleWriteInput, now: datetime,
    ) -> None:
        if preview is None:
            raise AccessError(409, "PREVIEW_TOKEN_INVALID", "预览凭证无效")
        if preview["status"] != "pending":
            raise AccessError(409, "PREVIEW_TOKEN_USED", "预览凭证已使用")
        if preview["expires_at"] <= now:
            raise AccessError(409, "PREVIEW_TOKEN_EXPIRED", "预览凭证已过期，请重新预览")
        if (
            preview["actor_type"] != actor.actor_type
            or preview["actor_account_id"] != actor.account_id
            or preview["actor_member_id"] != actor.member_id
            or preview["actor_session_id"] != actor.session_id
            or preview["role_id"] != role_id
            or preview["surface"] != data.surface
            or preview["tenant_id"] != (str(data.tenant_id) if data.tenant_id else None)
            or preview["base_version"] != data.version
            or preview["draft_digest"] != _draft_digest(data)
        ):
            raise AccessError(409, "PREVIEW_TOKEN_INVALID", "预览凭证与当前操作不匹配")

    def _audit(
        self, connection, request_id: str, actor: GovernanceActor, action: str,
        role_id: str, tenant_id: str | None, outcome: str, now: datetime, *,
        reason: str | None = None, before: dict | None = None, after: dict | None = None,
        role_versions: list[int] | None = None,
        authorization_snapshot: dict | None = None,
    ) -> None:
        TenantAuthRepository(connection).audit(
            request_id, actor.actor_type, actor.member_id, actor.account_id, tenant_id,
            action, "role", role_id, outcome, now, reason=reason, before=before, after=after,
            role_versions=role_versions, authorization_snapshot=authorization_snapshot,
        )

    def _record_rejection(
        self, actor: GovernanceActor | None, request_id: str, action: str,
        target_id: str, error: AccessError,
    ) -> None:
        if actor is None:
            return
        record_failure(
            self._database, request_id=request_id, action=action, target_type="role",
            target_id=target_id, outcome="denied" if error.status in {403, 404} else "rejected",
            reason=error.code, tenant_id=actor.tenant_id,
            actor_member_id=actor.member_id, actor_account_id=actor.account_id,
        )


def _action(row: dict, forced_surface: str | None = None) -> PermissionAction:
    return PermissionAction(
        code=row["code"], name=row["name"], description=row["description"] or "",
        risk="high" if row["is_high_risk"] else "low",
        surface=forced_surface or (
            "platform" if row["scope_kind"] == "platform" else "tenant_template"
        ),
        high_risk=bool(row["is_high_risk"]),
    )


def _role_action_surface(surface: str) -> str:
    return "platform" if surface == "platform" else "tenant_template"


def _grant_visible(row: dict, scopes: tuple[VisibleScope, ...]) -> bool:
    for scope in scopes:
        if scope.scope_type == "tenant":
            return True
        if row["scope_type"] == "tenant":
            continue
        if str(scope.organization_id) != str(row["scope_organization_id"]):
            continue
        if scope.scope_type == "organization":
            return True
        if scope.store_id is None:
            return True
        if str(scope.store_id) != str(row["scope_store_id"]):
            continue
        if scope.scope_type == "store":
            return True
        if scope.department_id is None or str(scope.department_id) == str(row["scope_department_id"]):
            return True
    return False


def _role(row: dict, surface: str) -> Role:
    return Role(
        id=row["id"], code=row["code"], name=row["name"], description=row["description"] or "",
        surface=surface, tenant_id=row["tenant_id"], tenant_name=row.get("tenant_name"),
        status=row["status"], version=row["version"], action_codes=row["action_codes"],
        affected_member_count=int(row["affected_member_count"]),
        built_in=_built_in(row),
    )


def _built_in(row: dict) -> bool:
    return (
        row["surface"] == "platform" and row["code"] in PLATFORM_BUILT_INS
        or row["surface"] != "platform" and row["code"] in TENANT_BUILT_INS
    )


def _draft_digest(data: RoleWriteInput | RolePreviewRequest) -> bytes:
    normalized = {
        "code": data.code,
        "name": data.name,
        "description": data.description,
        "surface": data.surface,
        "tenantId": str(data.tenant_id) if data.tenant_id else None,
        "version": data.version,
        "actionCodes": sorted(set(data.action_codes)),
    }
    return hashlib.sha256(
        json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).digest()


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")

def _role_snapshot(role: Role) -> dict:
    return {
        "roleId": str(role.id),
        "roleVersion": role.version,
        "surface": role.surface,
        "status": role.status,
        "actionCodes": role.action_codes,
    }
