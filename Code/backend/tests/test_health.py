import os
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app.main import create_app


class HealthTests(IsolatedAsyncioTestCase):
    async def test_health_reports_invitation_delivery_not_ready_without_key(self) -> None:
        with patch.dict(os.environ, {"HUAMEI_INVITATION_DELIVERY_PROVIDER": "controlled"}, clear=False):
            os.environ.pop("HUAMEI_INVITATION_OUTBOX_KEY", None)
            os.environ.pop("HUAMEI_MYSQL_URL", None)
            os.environ.pop("HUAMEI_RECOVERY_OUTBOX_KEY", None)
            os.environ.pop("HUAMEI_RECOVERY_DELIVERY_DIR", None)
            configured_app = create_app()
        async with AsyncClient(
            transport=ASGITransport(app=configured_app), base_url="http://testserver",
        ) as client:
            response = await client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "invitationDeliveryReady": False, "recoveryDeliveryReady": False})

    async def test_health_reports_invitation_delivery_ready_with_isolated_key(self) -> None:
        with TemporaryDirectory() as recovery_dir:
            with patch.dict(os.environ, {
                "HUAMEI_INVITATION_DELIVERY_PROVIDER": "controlled",
                "HUAMEI_INVITATION_OUTBOX_KEY": "isolated-health-test-key",
                "HUAMEI_RECOVERY_PROVIDER": "manual",
                "HUAMEI_RECOVERY_DELIVERY_DIR": recovery_dir,
                "HUAMEI_RECOVERY_OUTBOX_KEY": "isolated-recovery-test-key",
            }, clear=False):
                os.environ.pop("HUAMEI_MYSQL_URL", None)
                configured_app = create_app()
            async with AsyncClient(
                transport=ASGITransport(app=configured_app), base_url="http://testserver",
            ) as client:
                response = await client.get("/health")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {
                "status": "ok", "invitationDeliveryReady": True,
                "recoveryDeliveryReady": True,
            })

    def test_application_loads_environment_configuration(self) -> None:
        with patch.dict(os.environ, {"HUAMEI_APP_NAME": "测试管理后台"}, clear=False):
            configured_app = create_app()

        self.assertEqual(configured_app.title, "测试管理后台")

    async def test_health_remains_available_without_authentication_database(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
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
