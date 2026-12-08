from datetime import datetime

from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.access import VisibleScope
from app.services.access import ActorContext
from app.services.tenant_auth import TenantAuthService
from app.services.auth import AuthService
from app.services.tenancy_rules import PLATFORM_READ


def resolve_tenant_actor(
    repository: TenantAuthRepository, token: str | None, *, touch: bool = True,
) -> ActorContext:
    context = TenantAuthService.require_session(repository, token, touch=touch)
    return ActorContext(
        actor_type="tenant", tenant_id=context.tenant_id, actor_id=context.member_id,
        account_id=None, member_id=context.member_id, actions=context.actions,
        scopes=context.scopes, unrestricted=False, username=context.username,
        display_name=context.display_name, session_id=context.session_id,
    )


def resolve_platform_actor(connection, token: str | None, tenant_id: str) -> ActorContext:
    account, session_id, now = AuthService.require_session(AuthRepository(connection), token)
    repository = PermissionRepository(connection)
    actions = repository.tenant_actions(account["id"], tenant_id, now)
    if PLATFORM_READ not in actions:
        from app.services.access import AccessError
        raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
    scopes = tuple(
        VisibleScope(
            scope_type=row["scope_type"],
            organization_id=row["scope_organization_id"],
            store_id=row["scope_store_id"],
            department_id=row["scope_department_id"],
        )
        for row in repository.tenant_scopes(account["id"], tenant_id, now)
    )
    if not scopes:
        from app.services.access import AccessError
        raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
    return ActorContext(
        actor_type="platform", tenant_id=tenant_id, actor_id=account["id"],
        account_id=account["id"], member_id=None, actions=frozenset(actions),
        scopes=scopes, unrestricted=False, username=account["username"],
        display_name=account["display_name"], session_id=session_id,
    )