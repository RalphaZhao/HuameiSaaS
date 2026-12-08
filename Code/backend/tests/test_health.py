import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app.main import app, create_app


class HealthTests(IsolatedAsyncioTestCase):
    async def test_get_health_returns_ok(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            response = await client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "invitationDeliveryReady": False})

    def test_application_loads_environment_configuration(self) -> None:
        with patch.dict(os.environ, {"HUAMEI_APP_NAME": "测试管理后台"}):
            configured_app = create_app()

        self.assertEqual(configured_app.title, "测试管理后台")

    async def test_health_remains_available_without_authentication_database(self) -> None:
        with patch.dict(os.environ, {}):
            os.environ.pop("HUAMEI_MYSQL_URL", None)
            configured_app = create_app()

        async with AsyncClient(
            transport=ASGITransport(app=configured_app),
            base_url="http://testserver",
        ) as client:
            health = await client.get("/health")
            authentication = await client.get("/auth/me")

        self.assertEqual(health.status_code, 200)
        self.assertEqual(authentication.status_code, 503)
        self.assertEqual(authentication.json()["code"], "AUTH_UNAVAILABLE")
