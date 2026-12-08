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
        self.assertEqual(response.json(), {"status": "ok"})

    def test_application_loads_environment_configuration(self) -> None:
        with patch.dict(os.environ, {"HUAMEI_APP_NAME": "测试管理后台"}):
            configured_app = create_app()

        self.assertEqual(configured_app.title, "测试管理后台")
