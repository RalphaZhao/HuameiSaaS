from fastapi import FastAPI

from app.config import Settings
from app.database import Database
from app.routes.auth import router as auth_router
from app.routes.health import router as health_router
from app.routes.tenants import router as tenant_router
from app.services.auth import AuthService
from app.services.tenants import TenantService


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    database = Database(settings.mysql_url.get_secret_value()) if settings.mysql_url else None
    app.state.auth_service = AuthService(database) if database else None
    app.state.tenant_service = TenantService(database) if database else None
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(tenant_router)
    return app


app = create_app()
