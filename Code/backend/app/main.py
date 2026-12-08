from fastapi import FastAPI

from app.config import Settings
from app.database import Database
from app.routes.auth import router as auth_router
from app.routes.health import router as health_router
from app.services.auth import AuthService


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    app.state.auth_service = (
        AuthService(Database(settings.mysql_url.get_secret_value())) if settings.mysql_url else None
    )
    app.include_router(health_router)
    app.include_router(auth_router)
    return app


app = create_app()
