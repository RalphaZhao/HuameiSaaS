from app.database import Database
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.database.tenants import TenantRepository
from app.models.access import (
    PlatformOverview,
    TenantAccount,
    TenantContext,
    TenantOverview,
    VisibleScope,
    WorkspaceResponse,
)
from app.services.access import (
    AccessError,
    AccessContext,
    ActorContext,
    access_permissions,
    audit_success,
    now_utc,
    require_action,
    scope_allows_department,
    scope_allows_organization,
    scope_allows_store,
    visible_scope_models,
)
from app.services.actors import resolve_platform_actor, resolve_tenant_actor
from app.services.auth import AuthService
from app.services.tenant_auth import TenantAuthService
from app.services.tenancy_rules import (
    PLATFORM_OVERVIEW_READ,
    PLATFORM_READ,
    TENANT_OVERVIEW_READ,
    TENANT_WORKSPACE_READ,
)


class WorkspaceService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def tenant_workspace(self, token: str | None) -> WorkspaceResponse:
        with self._database.transaction() as connection:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
            require_action(context, TENANT_WORKSPACE_READ)
            return _workspace(context)

    def tenant_overview(self, token: str | None) -> TenantOverview:
        with self._database.transaction() as connection:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
            require_action(context, TENANT_OVERVIEW_READ)
            actor = ActorContext(
                actor_type="tenant", tenant_id=context.tenant_id, actor_id=context.member_id,
                account_id=None, member_id=context.member_id, actions=context.actions,
                scopes=context.scopes, unrestricted=False,
            )
            counts = _scoped_counts(connection, actor, context.tenant_id)
            return TenantOverview(
                tenant=_tenant(context), organizations=counts["organizations"],
                stores=counts["stores"], departments=counts["departments"], members=counts["members"],
            )

    def platform_overview(self, token: str | None) -> PlatformOverview:
        with self._database.transaction() as connection:
            account, _, now = AuthService.require_session(AuthRepository(connection), token)
            if not PermissionRepository(connection).has_global_action(
                account["id"], PLATFORM_OVERVIEW_READ, now,
            ):
                raise AccessError(403, "FORBIDDEN", "当前账号无权查看平台总览")
            tenants, total = TenantRepository(connection).list_tenants(
                account["id"], now, "", None, 1, 1000,
            )
            counts = {"organizations": 0, "stores": 0, "departments": 0, "members": 0}
            for tenant in tenants:
                tenant_counts = TenantOperationsRepository(connection).overview_counts(tenant["id"])
                for key in counts:
                    counts[key] += int(tenant_counts[key])
            return PlatformOverview(
                tenants=total,
                trial_tenants=sum(1 for tenant in tenants if tenant["status"] == "trial"),
                active_tenants=sum(1 for tenant in tenants if tenant["status"] == "active"),
                **counts,
            )

    def platform_tenant_workspace(
        self, tenant_id: str, token: str | None, request_id: str,
    ) -> WorkspaceResponse:
        with self._database.transaction() as connection:
            actor = resolve_platform_actor(connection, token, tenant_id)
            require_action(actor, TENANT_WORKSPACE_READ)
            tenant = TenantOperationsRepository(connection).tenant_access_window(tenant_id)
            if tenant is None:
                raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
            return WorkspaceResponse(
                account=TenantAccount(
                    id=actor.account_id, username=actor.username, display_name=actor.display_name,
                ),
                tenant=TenantContext(
                    id=tenant["id"], code=tenant["code"], name=tenant["name"], status=tenant["status"],
                ),
                permissions=access_permissions(actor.actions),
                visible_scopes=[],
            )


def _workspace(context: AccessContext) -> WorkspaceResponse:
    return WorkspaceResponse(
        account=TenantAccount(
            id=context.member_id, username=context.username, display_name=context.display_name,
        ),
        tenant=_tenant(context),
        permissions=access_permissions(context.actions),
        visible_scopes=list(context.scopes),
    )


def _tenant(context: AccessContext) -> TenantContext:
    return TenantContext(
        id=context.tenant_id, code=context.tenant_code, name=context.tenant_name,
        status=context.tenant_status,
    )


def _scoped_counts(connection, actor: ActorContext, tenant_id: str) -> dict[str, int]:
    repository = TenantOperationsRepository(connection)
    organizations = repository.list_organizations(tenant_id, "", "active")
    stores = repository.list_stores(tenant_id, "", "active")
    departments = repository.list_departments(tenant_id, "", "active")
    organization_ids = {
        row["id"] for row in organizations if scope_allows_organization(actor, row["id"])
    }
    store_ids = {
        row["id"] for row in stores
        if scope_allows_store(actor, row["organization_id"], row["id"])
    }
    department_ids = {
        row["id"] for row in departments
        if scope_allows_department(actor, row["organization_id"], row["store_id"], row["id"])
    }
    member_count = 0
    now = now_utc()
    for member in repository.list_members(tenant_id, "", "active"):
        scopes = [
            VisibleScope(
                organization_id=scope["scope_organization_id"], store_id=scope["scope_store_id"],
                department_id=scope["scope_department_id"],
            )
            for scope in repository.member_scopes(tenant_id, member["id"], now)
        ]
        if any(
            (
                scope.department_id is not None
                and scope_allows_department(
                    actor, str(scope.organization_id),
                    str(scope.store_id) if scope.store_id else None, str(scope.department_id),
                )
            ) or (
                scope.store_id is not None and scope.department_id is None
                and scope_allows_store(actor, str(scope.organization_id), str(scope.store_id))
            ) or (
                scope.store_id is None and scope.department_id is None
                and scope_allows_organization(actor, str(scope.organization_id))
            )
            for scope in scopes
        ):
            member_count += 1
    return {
        "organizations": len(organization_ids), "stores": len(store_ids),
        "departments": len(department_ids), "members": member_count,
    }