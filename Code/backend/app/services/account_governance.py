import hashlib
import json
from datetime import datetime
from uuid import uuid4

from app.database import Database
from app.database.account_governance import AccountGovernanceRepository
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.governance import (
    AccountBindingsReplace,
    AccountCreate,
    AccountList,
    AccountPermissions,
    AccountStatusChange,
    AccountUpdate,
    PlatformAccount,
    PlatformRoleBinding,
    RoleSummary,
)
from app.services.access import AccessError, now_utc, record_failure, utc
from app.services.auth import PASSWORDS, AuthService
from app.services.tenancy_rules import normalize_username


ACCOUNT_READ = "platform.account.read"
ACCOUNT_MANAGE = "platform.account.manage"


class AccountGovernanceService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_accounts(
        self, token: str | None, *, query: str, status: str | None, role_id: str | None,
        page: int, page_size: int,
    ) -> AccountList:
        with self._database.transaction() as connection:
            actor, _, now, actions = self._actor(connection, token, ACCOUNT_READ)
            repository = AccountGovernanceRepository(connection)
            rows = repository.list_accounts(query.strip(), status, role_id)
            admin_count = len(repository.active_admins(now))
            offset = (page - 1) * page_size
            return AccountList(
                items=[
                    self._view(repository, row, now, admin_count)
                    for row in rows[offset:offset + page_size]
                ],
                total=len(rows), page=page, page_size=page_size,
                permissions=self._permissions(actions),
            )

    def detail(self, account_id: str, token: str | None) -> PlatformAccount:
        with self._database.transaction() as connection:
            actor, _, now, _ = self._actor(connection, token, ACCOUNT_READ)
            repository = AccountGovernanceRepository(connection)
            row = repository.find_account(account_id)
            if row is None:
                raise _not_found()
            return self._view(repository, row, now, len(repository.active_admins(now)))

    def create_account(
        self, token: str | None, idempotency_key: str | None, request_id: str,
        data: AccountCreate,
    ) -> tuple[PlatformAccount, bool]:
        actor = None
        digest = _digest(data.model_dump(mode="json", by_alias=True))
        try:
            with self._database.transaction() as connection:
                actor, _, now, actions = self._actor(connection, token, ACCOUNT_MANAGE)
                repository = AccountGovernanceRepository(connection)
                operation = "platform.account.create"
                record = None
                if idempotency_key:
                    record = repository.begin_idempotency(
                        str(uuid4()), actor["id"], idempotency_key, operation, digest, now,
                    )
                    if record["status"] == "completed":
                        if record["operation"] != operation or record["request_digest"] != digest:
                            raise AccessError(409, "IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_CONFLICT")
                        return PlatformAccount.model_validate(_json(record["response_body"])), True
                if not _password_policy_valid(data.initial_password):
                    raise AccessError(
                        422, "PASSWORD_POLICY",
                        "密码需为12至128个字符，且包含大小写字母、数字、符号中的至少三类",
                    )
                username = normalize_username(data.username)
                if repository.find_account_by_username(username, for_update=True) is not None:
                    raise AccessError(409, "ACCOUNT_CONFLICT", "平台账号已存在")
                bindings = self._validated_bindings(
                    repository, actor, actions, now, [
                        {"role_id": str(role_id), "tenant_id": None, "scope_type": "tenant",
                         "organization_id": None, "store_id": None, "department_id": None}
                        for role_id in data.role_ids
                    ],
                )
                account_id = str(uuid4())
                repository.create_account(
                    account_id, username, data.display_name, data.contact,
                    PASSWORDS.hash(data.initial_password), now,
                )
                repository.replace_bindings(account_id, bindings, actor["id"], now)
                row = repository.find_account(account_id)
                result = self._view(repository, row, now, len(repository.active_admins(now)))
                self._audit(
                    connection, request_id, actor["id"], "platform.account.create",
                    account_id, "success", now, after=result.model_dump(mode="json", by_alias=True),
                )
                if record:
                    repository.complete_idempotency(
                        record["id"], 201, result.model_dump(mode="json", by_alias=True), now,
                    )
                return result, False
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action="platform.account.create",
                    target_type="platform_account", target_id="new", outcome="rejected",
                    reason=error.code, actor_account_id=actor["id"],
                )
            raise

    def update_profile(
        self, account_id: str, token: str | None, request_id: str, data: AccountUpdate,
    ) -> PlatformAccount:
        actor = None
        try:
            with self._database.transaction() as connection:
                actor, _, now, _ = self._actor(connection, token, ACCOUNT_MANAGE)
                repository = AccountGovernanceRepository(connection)
                row = repository.find_account(account_id, for_update=True)
                if row is None:
                    raise _not_found()
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "平台账号已被更新")
                before = self._view(repository, row, now, len(repository.active_admins(now)))
                repository.update_profile(account_id, data.display_name, data.contact, now)
                updated = repository.find_account(account_id)
                result = self._view(repository, updated, now, len(repository.active_admins(now)))
                self._audit(
                    connection, request_id, actor["id"], "platform.account.update", account_id,
                    "success", now, before=before.model_dump(mode="json", by_alias=True),
                    after=result.model_dump(mode="json", by_alias=True),
                )
                return result
        except AccessError as error:
            self._record_rejection(actor, request_id, "platform.account.update", account_id, error)
            raise

    def change_status(
        self, account_id: str, token: str | None, request_id: str, data: AccountStatusChange,
    ) -> PlatformAccount:
        actor = None
        try:
            with self._database.transaction() as connection:
                repository = AccountGovernanceRepository(connection)
                repository.lock_admin_role()
                actor, _, now, _ = self._actor(connection, token, ACCOUNT_MANAGE)
                row = repository.find_account(account_id, for_update=True)
                if row is None:
                    raise _not_found()
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "平台账号已被更新")
                bindings = repository.bindings(account_id, now)
                is_admin = any(item["code"] == "platform_admin" and item["tenant_id"] is None for item in bindings)
                if data.status == "disabled" and row["status"] == "active" and is_admin:
                    if len(repository.active_admins(now)) == 1:
                        raise AccessError(409, "LAST_PLATFORM_ADMIN_PROTECTED", "不能停用最后一位平台管理员")
                before = self._view(
                    repository, {**row, "last_admin": is_admin}, now,
                    len(repository.active_admins(now)),
                )
                repository.set_status(account_id, data.status, now)
                repository.revoke_sessions(account_id, now)
                updated = repository.find_account(account_id)
                result = self._view(repository, updated, now, len(repository.active_admins(now)))
                self._audit(
                    connection, request_id, actor["id"], "platform.account.status", account_id,
                    "success", now, reason=data.reason,
                    before=before.model_dump(mode="json", by_alias=True),
                    after=result.model_dump(mode="json", by_alias=True),
                )
                return result
        except AccessError as error:
            self._record_rejection(actor, request_id, "platform.account.status", account_id, error)
            raise

    def replace_bindings(
        self, account_id: str, token: str | None, request_id: str, data: AccountBindingsReplace,
    ) -> PlatformAccount:
        actor = None
        try:
            with self._database.transaction() as connection:
                repository = AccountGovernanceRepository(connection)
                admin_role = repository.lock_admin_role()
                actor, _, now, actions = self._actor(connection, token, ACCOUNT_MANAGE)
                row = repository.find_account(account_id, for_update=True)
                if row is None:
                    raise _not_found()
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "平台账号已被更新")
                requested = [
                    {
                        "role_id": str(binding.role_id), "tenant_id": str(binding.tenant_id) if binding.tenant_id else None,
                        "scope_type": binding.scope_type,
                        "organization_id": str(binding.organization_id) if binding.organization_id else None,
                        "store_id": str(binding.store_id) if binding.store_id else None,
                        "department_id": str(binding.department_id) if binding.department_id else None,
                    }
                    for binding in data.bindings
                ]
                bindings = self._validated_bindings(repository, actor, actions, now, requested)
                current = repository.bindings(account_id, now)
                was_admin = any(item["code"] == "platform_admin" and item["tenant_id"] is None for item in current)
                remains_admin = any(
                    item["role_id"] == admin_role["id"] and item["tenant_id"] is None
                    for item in bindings
                )
                if was_admin and not remains_admin and len(repository.active_admins(now)) == 1:
                    raise AccessError(409, "LAST_PLATFORM_ADMIN_PROTECTED", "不能移除最后一位平台管理员")
                before = self._view(repository, row, now, len(repository.active_admins(now)))
                repository.replace_bindings(account_id, bindings, actor["id"], now)
                repository.bump_epoch(account_id, now)
                updated = repository.find_account(account_id)
                result = self._view(repository, updated, now, len(repository.active_admins(now)))
                self._audit(
                    connection, request_id, actor["id"], "platform.account.roles", account_id,
                    "success", now, reason=data.reason,
                    before=before.model_dump(mode="json", by_alias=True),
                    after=result.model_dump(mode="json", by_alias=True),
                )
                return result
        except AccessError as error:
            self._record_rejection(actor, request_id, "platform.account.roles", account_id, error)
            raise

    def _actor(self, connection, token: str | None, action: str):
        account, session_id, now = AuthService.require_session(AuthRepository(connection), token)
        actions = PermissionRepository(connection).global_actions(account["id"], now)
        if action not in actions:
            raise _not_found()
        return account, session_id, now, actions

    def _validated_bindings(
        self, repository: AccountGovernanceRepository, actor: dict, actions: set[str],
        now: datetime, requested: list[dict],
    ) -> list[dict]:
        role_ids = [item["role_id"] for item in requested]
        binding_keys = [(item["role_id"], item["tenant_id"] or "") for item in requested]
        if len(binding_keys) != len(set(binding_keys)):
            raise AccessError(409, "DUPLICATE_ROLE_BINDING", "角色绑定重复")
        unique_role_ids = list(set(role_ids))
        roles = {row["id"]: row for row in repository.roles(unique_role_ids, active_only=True)}
        if len(roles) != len(unique_role_ids):
            raise _not_found()
        granted_actions = repository.role_actions(unique_role_ids)
        if any(not granted_actions.get(role_id, set()) <= actions for role_id in role_ids):
            raise AccessError(403, "SCOPE_EXPANSION_DENIED", "授权范围超过操作者权限")
        result = []
        for item in requested:
            role = roles[item["role_id"]]
            tenant_id = item["tenant_id"]
            if tenant_id:
                if not repository.tenant_exists(tenant_id):
                    raise _not_found()
                if not repository.tenant_scope_valid(
                    tenant_id, item["organization_id"], item["store_id"], item["department_id"],
                ):
                    raise _not_found()
                if not repository.actor_can_tenant(actor["id"], tenant_id, now):
                    raise AccessError(403, "SCOPE_EXPANSION_DENIED", "不能授予未获授权的租户范围")
            elif any((item["organization_id"], item["store_id"], item["department_id"])):
                raise _not_found()
            result.append({**item, "role_version": role["version"]})
        return result

    def _view(
        self, repository: AccountGovernanceRepository, row: dict, now: datetime,
        admin_count: int,
    ) -> PlatformAccount:
        bindings = []
        for item in repository.bindings(row["id"], now):
            role = RoleSummary(
                id=item["role_id"], code=item["code"], name=item["name"],
                surface="platform", version=item["role_version"],
            )
            bindings.append(PlatformRoleBinding(
                id=item["id"], role=role, tenant_id=item["tenant_id"],
                scope_type=item["scope_type"],
                organization_id=item["scope_organization_id"],
                store_id=item["scope_store_id"], department_id=item["scope_department_id"],
                status=item["status"],
            ))
        is_admin = any(item.role.code == "platform_admin" and item.tenant_id is None for item in bindings)
        return PlatformAccount(
            id=row["id"], username=row["username"], display_name=row["display_name"],
            contact=row["contact"], status=row["status"], version=row["version"],
            auth_epoch=row["auth_epoch"], last_admin=is_admin and admin_count == 1,
            roles=bindings, bindings=bindings, created_at=utc(row["created_at"]),
            last_login_at=utc(row.get("last_login_at")),
        )

    @staticmethod
    def _permissions(actions: set[str]) -> AccountPermissions:
        can_manage = ACCOUNT_MANAGE in actions
        return AccountPermissions(
            can_create=can_manage, can_update=can_manage,
            can_change_status=can_manage, can_bind_roles=can_manage,
        )

    def _audit(
        self, connection, request_id: str, actor_id: str, action: str, account_id: str,
        outcome: str, now: datetime, *, reason: str | None = None,
        before: dict | None = None, after: dict | None = None,
    ) -> None:
        TenantAuthRepository(connection).audit(
            request_id, "platform", None, actor_id, None, action, "platform_account",
            account_id, outcome, now, reason=reason, before=before, after=after,
        )

    def _record_rejection(
        self, actor: dict | None, request_id: str, action: str, account_id: str,
        error: AccessError,
    ) -> None:
        if actor is None:
            return
        record_failure(
            self._database, request_id=request_id, action=action,
            target_type="platform_account", target_id=account_id,
            outcome="denied" if error.status == 404 else "rejected", reason=error.code,
            actor_account_id=actor["id"],
        )


def _password_policy_valid(password: str) -> bool:
    categories = sum((
        any(character.islower() for character in password),
        any(character.isupper() for character in password),
        any(character.isdigit() for character in password),
        any(not character.isalnum() for character in password),
    ))
    return 12 <= len(password) <= 128 and categories >= 3


def _digest(value: dict) -> bytes:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).digest()


def _json(value) -> dict:
    return json.loads(value) if isinstance(value, str) else value


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")