import os
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

from app.routes.access_common import AUTH_UNAVAILABLE_MESSAGE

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
        self.assertEqual(response.json(), {
            "status": "ok", "authenticationReady": False,
            "invitationDeliveryReady": False, "recoveryDeliveryReady": False,
        })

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
                "status": "ok", "authenticationReady": False,
                "invitationDeliveryReady": True, "recoveryDeliveryReady": True,
            })

    async def test_health_reports_authentication_ready_when_mysql_is_configured(self) -> None:
        with patch.dict(os.environ, {
            "HUAMEI_MYSQL_URL": "mysql://dev_user:dev_password@127.0.0.1:3306/dev_db",
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
            "HUAMEI_AUTH_ORIGINS": "http://127.0.0.1:5173",
        }, clear=True):
            configured_app = create_app()
        async with AsyncClient(
            transport=ASGITransport(app=configured_app), base_url="http://testserver",
        ) as client:
            health = await client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["authenticationReady"])

    async def test_all_tenant_auth_routes_require_configured_database(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HUAMEI_MYSQL_URL", None)
            configured_app = create_app()
        session_id = str(uuid4())
        token = "x" * 32
        requests = [
            ("get", "/tenant/auth/me", None),
            ("post", "/tenant/auth/login", {
                "tenantCode": "TENANT-01", "username": "tenant-admin",
                "password": "TenantPass!123",
            }),
            ("get", "/tenant/auth/sessions", None),
            ("post", f"/tenant/auth/sessions/{session_id}/revoke", {"reason": "测试撤销"}),
            ("post", "/tenant/auth/logout", {}),
            ("post", "/tenant/auth/invitations/verify", {"token": token}),
            ("post", "/tenant/auth/invitations/activate", {
                "token": token, "password": "TenantPass!123",
            }),
        ]
        async with AsyncClient(
            transport=ASGITransport(app=configured_app), base_url="http://testserver",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as client:
            responses = [
                await client.request(method, path, json=body)
                for method, path, body in requests
            ]
        for response in responses:
            self.assertEqual(response.status_code, 503, response.text)
            self.assertEqual(response.json()["code"], "AUTH_UNAVAILABLE")
            self.assertEqual(response.json()["message"], AUTH_UNAVAILABLE_MESSAGE)

    async def test_database_connection_errors_return_auth_unavailable(self) -> None:
        with patch.dict(os.environ, {
            "HUAMEI_MYSQL_URL": "mysql://dev_user:dev_password@127.0.0.1:1/dev_db",
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
            "HUAMEI_AUTH_ORIGINS": "http://127.0.0.1:5173",
        }, clear=True):
            configured_app = create_app()
        async with AsyncClient(
            transport=ASGITransport(app=configured_app), base_url="http://testserver",
        ) as client:
            health = await client.get("/health")
            platform = await client.get("/auth/me")
            tenant = await client.get("/tenant/auth/me")
            business = await client.get("/access/actions?surface=platform")
        self.assertTrue(health.json()["authenticationReady"])
        for response in (platform, tenant):
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["code"], "AUTH_UNAVAILABLE")
            self.assertEqual(response.json()["message"], AUTH_UNAVAILABLE_MESSAGE)
        self.assertEqual(business.status_code, 503)
        self.assertEqual(business.json()["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(business.json()["message"], "服务暂不可用")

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
