from dataclasses import asdict

from app.database import Database
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.security_policies import SecurityPolicyRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.security import (
    PolicyPermissions, PolicyUpdate, SecurityPolicy, SecurityPolicyResponse,
)
from app.services.access import (
    AccessError, now_utc, record_failure, scope_allows_tenant_global, utc,
)
from app.services.actors import resolve_platform_actor
from app.services.auth import AuthService
from app.services.reauth import ReauthService
from app.services.tenant_auth import TenantAuthService


PLATFORM_READ = "platform.security.policy.read"
PLATFORM_MANAGE = "platform.security.policy.manage"
TENANT_READ = "tenant.security.policy.read"
TENANT_MANAGE = "tenant.security.policy.manage"


class SecurityPolicyService:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._reauth = ReauthService(database)

    def platform_policy(self, token: str | None) -> SecurityPolicyResponse:
        with self._database.transaction() as connection:
            account, _, now, actions = self._platform_actor(connection, token, PLATFORM_READ)
            policy = SecurityPolicyRepository(connection).platform_policy()
            return _policy_response(
                policy, can_read=PLATFORM_READ in actions,
                can_edit=PLATFORM_MANAGE in actions,
            )

    def tenant_policy_for_platform(
        self, tenant_id: str, token: str | None,
    ) -> SecurityPolicyResponse:
        with self._database.transaction() as connection:
            actor = resolve_platform_actor(connection, token, tenant_id)
            if TENANT_READ not in actor.actions or not scope_allows_tenant_global(actor):
                raise _not_found()
            return _policy_response(
                SecurityPolicyRepository(connection).tenant_policy(tenant_id),
                can_read=TENANT_READ in actor.actions,
                can_edit=TENANT_MANAGE in actor.actions,
            )

    def tenant_policy(self, token: str | None) -> SecurityPolicyResponse:
        with self._database.transaction() as connection:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
            if TENANT_READ not in context.actions or not scope_allows_tenant_global(context):
                raise _not_found()
            return _policy_response(
                SecurityPolicyRepository(connection).tenant_policy(context.tenant_id),
                can_read=TENANT_READ in context.actions,
                can_edit=TENANT_MANAGE in context.actions,
            )

    def update_platform(
        self, token: str | None, data: PolicyUpdate, proof: str | None, request_id: str,
        request_method: str, request_path: str,
    ) -> SecurityPolicyResponse:
        return self._update(
            None, token, data, proof, request_id, platform=True,
            request_method=request_method, request_path=request_path,
        )

    def update_tenant_for_platform(
        self, tenant_id: str, token: str | None, data: PolicyUpdate,
        proof: str | None, request_id: str, request_method: str, request_path: str,
    ) -> SecurityPolicyResponse:
        return self._update(
            tenant_id, token, data, proof, request_id, platform=True,
            request_method=request_method, request_path=request_path,
        )

    def update_tenant(
        self, token: str | None, data: PolicyUpdate, proof: str | None, request_id: str,
        request_method: str, request_path: str,
    ) -> SecurityPolicyResponse:
        return self._update(
            None, token, data, proof, request_id, platform=False,
            request_method=request_method, request_path=request_path,
        )

    def _update(
        self, tenant_id: str | None, token: str | None, data: PolicyUpdate,
        proof: str | None, request_id: str, *, platform: bool,
        request_method: str, request_path: str,
    ) -> SecurityPolicyResponse:
        actor_type = "system"
        actor_account_id: str | None = None
        actor_member_id: str | None = None
        audit_tenant_id = tenant_id
        target_id = tenant_id or "platform"
        action = TENANT_MANAGE if tenant_id else PLATFORM_MANAGE
        can_read = False
        can_edit = False
        try:
            with self._database.transaction() as connection:
                policies = SecurityPolicyRepository(connection)
                if platform and tenant_id is None:
                    account, session_id, now = AuthService.require_session(
                        AuthRepository(connection), token,
                    )
                    actor_type = "platform"
                    actor_account_id = account["id"]
                    permissions = PermissionRepository(connection).global_actions(
                        account["id"], now,
                    )
                    if PLATFORM_MANAGE not in permissions:
                        raise _not_found()
                    can_read = PLATFORM_READ in permissions
                    can_edit = True
                    policy = policies.platform_policy(for_update=True)
                    auth_epoch = int(account["auth_epoch"])
                elif platform:
                    account, _, now = AuthService.require_session(
                        AuthRepository(connection), token,
                    )
                    actor_type = "platform"
                    actor_account_id = account["id"]
                    platform_actor = resolve_platform_actor(connection, token, tenant_id)
                    if (
                        TENANT_MANAGE not in platform_actor.actions
                        or not scope_allows_tenant_global(platform_actor)
                    ):
                        raise _not_found()
                    can_read = TENANT_READ in platform_actor.actions
                    can_edit = True
                    policy = policies.tenant_policy(tenant_id, for_update=True)
                    auth_epoch = _account_epoch(connection, platform_actor.account_id)
                    session_id = platform_actor.session_id or ""
                    audit_tenant_id = tenant_id
                else:
                    context = TenantAuthService.require_session(
                        TenantAuthRepository(connection), token,
                    )
                    actor_type = "tenant"
                    actor_member_id = context.member_id
                    if TENANT_MANAGE not in context.actions or not scope_allows_tenant_global(context):
                        raise _not_found()
                    can_read = TENANT_READ in context.actions
                    can_edit = True
                    member = TenantAuthRepository(connection).find_session_member(
                        context.tenant_id, context.member_id,
                    )
                    if member is None:
                        raise _not_found()
                    tenant_id = context.tenant_id
                    audit_tenant_id = tenant_id
                    action = TENANT_MANAGE
                    policy = policies.tenant_policy(tenant_id, for_update=True)
                    target_id = policy.id
                    auth_epoch = int(member["auth_epoch"])
                    now = now_utc()
                    session_id = context.session_id or ""
                target_id = policy.id
                if policy.version != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "安全策略已被更新")
                self._reauth.consume(
                    connection, proof, actor_type=actor_type, account_id=actor_account_id,
                    member_id=actor_member_id, tenant_id=audit_tenant_id, session_id=session_id,
                    auth_epoch=auth_epoch, action=action,
                    resource_type="security_policy", resource_id=policy.id,
                    resource_version=policy.version,
                    request_method=request_method, request_path=request_path,
                )
                before = _policy_view(policy).model_dump(mode="json", by_alias=True)
                policies.update_policy(
                    policy.id, data.model_dump(mode="python"),
                    actor_account_id or actor_member_id, now,
                )
                updated = (
                    policies.platform_policy()
                    if platform and tenant_id is None
                    else policies.tenant_policy(tenant_id)
                )
                result = _policy_view(updated)
                TenantAuthRepository(connection).audit(
                    request_id, actor_type, actor_member_id, actor_account_id, audit_tenant_id,
                    action, "security_policy", policy.id, "success", now,
                    reason="POLICY_UPDATED", before=before,
                    after=result.model_dump(mode="json", by_alias=True),
                    policy_version=result.version,
                )
                return _policy_response(updated, can_read=can_read, can_edit=can_edit)
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action=action,
                target_type="security_policy", target_id=target_id,
                outcome="denied" if error.status in {401, 403, 404} else "rejected",
                reason=error.code, tenant_id=audit_tenant_id,
                actor_member_id=actor_member_id, actor_account_id=actor_account_id,
            )
            raise

    @staticmethod
    def _platform_actor(connection, token: str | None, action: str):
        account, session_id, now = AuthService.require_session(AuthRepository(connection), token)
        actions = PermissionRepository(connection).global_actions(account["id"], now)
        if action not in actions:
            raise _not_found()
        return account, session_id, now, actions


def _account_epoch(connection, account_id: str | None) -> int:
    if account_id is None:
        raise _not_found()
    with connection.cursor() as cursor:
        cursor.execute("SELECT auth_epoch FROM platform_accounts WHERE id = %s", (account_id,))
        row = cursor.fetchone()
    if row is None:
        raise _not_found()
    return int(row["auth_epoch"])


def _policy_view(policy) -> SecurityPolicy:
    values = asdict(policy)
    values["updated_at"] = utc(policy.updated_at)
    return SecurityPolicy(**values)


def _policy_response(
    policy, *, can_read: bool, can_edit: bool,
) -> SecurityPolicyResponse:
    return SecurityPolicyResponse(
        policy=_policy_view(policy),
        permissions=PolicyPermissions(can_read=can_read, can_edit=can_edit),
    )


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
