from datetime import datetime

from app.database import Database
from app.database.member_grants import MemberGrantRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.governance import (
    EffectivePermissionCheck,
    EffectivePermissionCheckInput,
    EffectiveRoleVersion,
    EffectiveScopeChain,
)
from app.services.access import (
    AccessError, require_action, scope_allows_department_manage, scope_allows_organization_manage,
    scope_allows_store_manage, scope_allows_tenant_global,
)
from app.services.actors import resolve_platform_actor, resolve_tenant_actor
from app.services.grant_common import scope_covers, utc_naive


EFFECTIVE_CHECK = "access.effective.check"


class EffectivePermissionService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def check(
        self, tenant_id: str, token: str | None, *, platform: bool,
        data: EffectivePermissionCheckInput,
    ) -> EffectivePermissionCheck:
        with self._database.transaction() as connection:
            actor = (
                resolve_platform_actor(connection, token, tenant_id)
                if platform else resolve_tenant_actor(TenantAuthRepository(connection), token)
            )
            require_action(actor, EFFECTIVE_CHECK)
            tenant_id = actor.tenant_id if not platform else tenant_id
            repository = MemberGrantRepository(connection)
            if repository.lock_tenant(tenant_id) is None:
                raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
            at = utc_naive(data.at)
            organization_id = str(data.organization_id) if data.organization_id else None
            store_id = str(data.store_id) if data.store_id else None
            department_id = str(data.department_id) if data.department_id else None
            valid_chain = repository.scope_chain_valid(
                tenant_id, organization_id, store_id, department_id,
            )
            if not self._actor_scope_allowed(
                actor, data.scope_type, organization_id, store_id, department_id,
            ):
                return _denied(0, [], valid_chain, "SCOPE_NOT_VISIBLE", "检查范围超出当前账号授权")
            if data.target_type and data.target_id:
                expected = {
                    "tenant": None,
                    "organization": organization_id,
                    "store": store_id,
                    "department": department_id,
                }[data.target_type]
                if expected is not None and str(data.target_id) != expected:
                    return _denied(
                        0, [], valid_chain, "TARGET_SCOPE_MISMATCH",
                        "目标对象与检查范围不一致",
                    )
            if data.subject_type == "platform_account":
                if not platform:
                    raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
                return self._platform_subject(
                    repository, tenant_id, data, at, valid_chain,
                    organization_id, store_id, department_id,
                )
            return self._tenant_subject(
                repository, actor, tenant_id, data, at, valid_chain,
                organization_id, store_id, department_id,
            )

    def _tenant_subject(
        self, repository: MemberGrantRepository, actor, tenant_id: str,
        data: EffectivePermissionCheckInput, at: datetime, valid_chain: bool,
        organization_id: str | None, store_id: str | None, department_id: str | None,
    ) -> EffectivePermissionCheck:
        member_id = str(data.member_id or data.subject_id)
        member = repository.find_member(tenant_id, member_id)
        if member is None:
            raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
        all_grants = repository.grants(tenant_id, member_id)
        if not actor.unrestricted and not scope_allows_tenant_global(actor) and actor.member_id != member_id:
            if not any(self._scope_visible(actor, row) for row in all_grants):
                raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
        if not valid_chain:
            return _denied(member["auth_epoch"], [], False, "SCOPE_CHAIN_INVALID", "组织父子链不成立")
        tenant_status = repository.tenant_status(tenant_id)
        if tenant_status not in {"trial", "active"}:
            return _denied(member["auth_epoch"], [], True, "TENANT_INACTIVE", "租户当前不可用")
        if member["status"] != "active":
            return _denied(member["auth_epoch"], [], True, "ACCOUNT_DISABLED", "成员账号未启用")
        roles: dict[str, dict] = {}
        denied: list[str] = []
        for grant in repository.effective_grants(tenant_id, member_id, at):
            if grant["role_version"] != grant["current_role_version"]:
                denied.append("ROLE_VERSION_STALE")
                continue
            if not scope_covers(grant, data.scope_type, organization_id, store_id, department_id):
                continue
            actions = repository.role_actions(tenant_id, grant["role_id"])
            if data.action_code in actions:
                roles[grant["role_id"]] = grant
        versions = [
            EffectiveRoleVersion(role_id=role_id, role_name=row["role_name"], version=row["role_version"])
            for role_id, row in roles.items()
        ]
        if not versions:
            denied.append("NO_MATCHING_EFFECTIVE_GRANT")
            return _denied(member["auth_epoch"], versions, True, *denied)
        return EffectivePermissionCheck(
            allowed=True, reasons=["MATCHING_EFFECTIVE_GRANT"], denied_reasons=[],
            role_versions=versions, auth_epoch=member["auth_epoch"],
            scope_chain=EffectiveScopeChain(valid=True, message="组织范围链有效"),
        )

    def _platform_subject(
        self, repository: MemberGrantRepository, tenant_id: str,
        data: EffectivePermissionCheckInput, at: datetime, valid_chain: bool,
        organization_id: str | None, store_id: str | None, department_id: str | None,
    ) -> EffectivePermissionCheck:
        account_id = str(data.subject_id or data.member_id)
        account = repository.platform_account(account_id)
        if account is None:
            raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
        if not valid_chain:
            return _denied(account["auth_epoch"], [], False, "SCOPE_CHAIN_INVALID", "组织父子链不成立")
        if account["status"] != "active":
            return _denied(account["auth_epoch"], [], True, "ACCOUNT_DISABLED", "平台账号未启用")
        matched: dict[str, dict] = {}
        denied: list[str] = []
        for row in repository.platform_effective_roles(account_id, tenant_id, at):
            if row["role_version"] != row["current_role_version"]:
                denied.append("ROLE_VERSION_STALE")
                continue
            if row["action_code"] != data.action_code:
                continue
            if not self._platform_scope_matches(
                row, data.scope_type, organization_id, store_id, department_id,
            ):
                continue
            matched[row["role_id"]] = row
        versions = [
            EffectiveRoleVersion(role_id=role_id, role_name=row["role_name"], version=row["role_version"])
            for role_id, row in matched.items()
        ]
        if not versions:
            denied.append("NO_MATCHING_EFFECTIVE_GRANT")
            return _denied(account["auth_epoch"], versions, True, *denied)
        return EffectivePermissionCheck(
            allowed=True, reasons=["MATCHING_EFFECTIVE_GRANT"], denied_reasons=[],
            role_versions=versions, auth_epoch=account["auth_epoch"],
            scope_chain=EffectiveScopeChain(valid=True, message="组织范围链有效"),
        )

    @staticmethod
    def _actor_scope_allowed(
        actor, scope_type: str, organization_id: str | None, store_id: str | None,
        department_id: str | None,
    ) -> bool:
        if actor.unrestricted or scope_allows_tenant_global(actor):
            return True
        if scope_type == "tenant":
            return False
        if scope_type == "organization":
            return organization_id is not None and scope_allows_organization_manage(
                actor, organization_id,
            )
        if scope_type == "store":
            return (
                organization_id is not None and store_id is not None
                and scope_allows_store_manage(actor, organization_id, store_id)
            )
        return (
            organization_id is not None and store_id is not None and department_id is not None
            and scope_allows_department_manage(actor, organization_id, store_id, department_id)
        )

    @staticmethod
    def _scope_visible(actor, grant: dict) -> bool:
        if grant["scope_type"] == "tenant":
            return scope_allows_tenant_global(actor)
        if grant["scope_department_id"]:
            return scope_allows_department_manage(
                actor, grant["scope_organization_id"], grant["scope_store_id"],
                grant["scope_department_id"],
            )
        if grant["scope_store_id"]:
            return scope_allows_store_manage(
                actor, grant["scope_organization_id"], grant["scope_store_id"],
            )
        return scope_allows_organization_manage(actor, grant["scope_organization_id"])

    @staticmethod
    def _platform_scope_matches(
        row: dict, scope_type: str, organization_id: str | None, store_id: str | None,
        department_id: str | None,
    ) -> bool:
        if row["tenant_id"] is None or row["scope_type"] == "tenant":
            return True
        if row["scope_type"] == "organization":
            return row["scope_organization_id"] == organization_id
        if row["scope_type"] == "store":
            return row["scope_organization_id"] == organization_id and row["scope_store_id"] == store_id
        return (
            row["scope_organization_id"] == organization_id
            and row["scope_store_id"] == store_id
            and row["scope_department_id"] == department_id
        )


def _denied(
    auth_epoch: int, roles: list[EffectiveRoleVersion], chain_valid: bool,
    *reasons: str,
) -> EffectivePermissionCheck:
    reason_list = [reason for reason in reasons if reason]
    return EffectivePermissionCheck(
        allowed=False, reasons=[], denied_reasons=reason_list or ["NO_MATCHING_EFFECTIVE_GRANT"],
        role_versions=roles, auth_epoch=auth_epoch,
        scope_chain=EffectiveScopeChain(
            valid=chain_valid,
            message="组织范围链有效" if chain_valid else "组织父子链不成立",
        ),
    )