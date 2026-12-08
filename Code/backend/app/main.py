from fastapi import FastAPI

from app.config import Settings
from app.database import Database
from app.routes.access_governance import (
    access_router, platform_router as access_platform_router,
    tenant_role_router as access_tenant_role_router,
)
from app.routes.account_governance import router as account_governance_router
from app.routes.admin_sessions import (
    platform_router as admin_platform_session_router,
    tenant_router as admin_tenant_session_router,
)
from app.routes.audit import (
    platform_router as audit_platform_router, tenant_router as audit_tenant_router,
)
from app.routes.exports import (
    platform_router as export_platform_router, tenant_router as export_tenant_router,
)
from app.routes.reauth import router as reauth_router
from app.routes.recovery import router as recovery_router
from app.routes.security_policy import (
    platform_router as policy_platform_router, tenant_router as policy_tenant_router,
)
from app.routes.auth import router as auth_router
from app.routes.health import router as health_router
from app.routes.member_grants import (
    access_router as effective_access_router, platform_router as platform_grant_router,
    tenant_router as tenant_grant_router,
)
from app.routes.member_access import (
    platform_tenant_router as platform_member_router, tenant_router as tenant_member_router,
)
from app.routes.organization_access import (
    platform_access_router, platform_tenant_router, tenant_router,
)
from app.routes.tenant_auth import router as tenant_auth_router
from app.routes.tenants import router as platform_tenant_upstream_router
from app.services.access_governance import AccessGovernanceService
from app.services.account_governance import AccountGovernanceService
from app.services.admin_sessions import AdminSessionService
from app.services.audit import AuditService
from app.services.auth import AuthService
from app.services.exports import ExportService
from app.services.reauth import ReauthService
from app.services.recovery import RecoveryService
from app.services.security_policy import SecurityPolicyService
from app.services.departments import DepartmentService
from app.services.effective_permissions import EffectivePermissionService
from app.services.member_grants import MemberGrantService
from app.services.members import MemberService
from app.services.organizations import OrganizationService
from app.services.production import validate_production
from app.services.tenant_auth import TenantAuthService
from app.services.workspaces import WorkspaceService
from app.services.tenants import TenantService


def create_app() -> FastAPI:
    settings = Settings()
    validate_production(settings)
    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    database = Database(settings.mysql_url.get_secret_value()) if settings.mysql_url else None
    app.state.auth_service = AuthService(database) if database else None
    app.state.reauth_service = ReauthService(database) if database else None
    app.state.recovery_service = RecoveryService(database, settings) if database else None
    app.state.security_policy_service = SecurityPolicyService(database) if database else None
    app.state.admin_session_service = AdminSessionService(database) if database else None
    app.state.audit_service = AuditService(database) if database else None
    app.state.export_service = ExportService(database, settings) if database else None
    app.state.account_governance_service = AccountGovernanceService(database) if database else None
    app.state.access_governance_service = AccessGovernanceService(database) if database else None
    app.state.tenant_service = TenantService(database) if database else None
    app.state.tenant_auth_service = TenantAuthService(database) if database else None
    app.state.workspace_service = WorkspaceService(database) if database else None
    app.state.organization_service = OrganizationService(database) if database else None
    app.state.department_service = DepartmentService(database) if database else None
    app.state.member_service = MemberService(database, settings) if database else None
    app.state.member_grant_service = MemberGrantService(database) if database else None
    app.state.effective_permission_service = EffectivePermissionService(database) if database else None
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(reauth_router)
    app.include_router(recovery_router)
    app.include_router(policy_platform_router)
    app.include_router(policy_tenant_router)
    app.include_router(admin_platform_session_router)
    app.include_router(admin_tenant_session_router)
    app.include_router(audit_platform_router)
    app.include_router(audit_tenant_router)
    app.include_router(export_platform_router)
    app.include_router(export_tenant_router)
    app.include_router(account_governance_router)
    app.include_router(access_router)
    app.include_router(access_platform_router)
    app.include_router(access_tenant_role_router)
    app.include_router(platform_tenant_upstream_router)
    app.include_router(tenant_auth_router)
    app.include_router(tenant_router)
    app.include_router(tenant_member_router)
    app.include_router(tenant_grant_router)
    app.include_router(platform_grant_router)
    app.include_router(effective_access_router)
    app.include_router(platform_access_router)
    app.include_router(platform_tenant_router)
    app.include_router(platform_member_router)
    return app


app = create_app()
