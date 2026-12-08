from fastapi import FastAPI

from app.config import Settings
from app.routes.health import router as health_router


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(title=settings.app_name)
    app.include_router(health_router)
    return app


app = create_app()
