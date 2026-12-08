import os
from contextlib import contextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_app
from app.models.access import DepartmentCreate, MemberScopeReplace
from app.services.access import access_permissions, record_failure
from app.services.tenancy_rules import TENANT_ADMIN_ACTIONS


class AccessUnitTests(IsolatedAsyncioTestCase):
    def test_default_tenant_admin_actions_include_member_and_organization_management(self) -> None:
        permissions = access_permissions(set(TENANT_ADMIN_ACTIONS))
        self.assertTrue(permissions.can_read_organizations)
        self.assertTrue(permissions.can_manage_organizations)
        self.assertTrue(permissions.can_read_members)
        self.assertTrue(permissions.can_manage_members)
        self.assertIn("tenant.member.scope", permissions.actions)

    def test_department_and_member_scope_models_validate_chain(self) -> None:
        with self.assertRaises(ValidationError):
            DepartmentCreate.model_validate({
                "organizationId": str(uuid4()), "storeId": None,
                "code": "DEPT", "name": "部门", "scope": "store",
            })
        with self.assertRaises(ValidationError):
            MemberScopeReplace.model_validate({
                "version": 1, "roleId": str(uuid4()), "organizationId": str(uuid4()),
                "storeId": None, "departmentId": str(uuid4()),
            })

    def test_failure_audit_log_is_structured_and_non_sensitive(self) -> None:
        class BrokenDatabase:
            @contextmanager
            def transaction(self):
                raise RuntimeError("database unavailable")
                yield

        with self.assertLogs("app.services.access", level="WARNING") as captured:
            record_failure(
                BrokenDatabase(), request_id="test-request", action="tenant.member.status",
                target_type="tenant_member", target_id="secret-target", outcome="rejected",
                reason="LAST_ADMIN_PROTECTED:private detail", tenant_id="tenant-id",
                actor_member_id="member-id",
            )
        output = captured.output[0]
        self.assertIn("failure_audit_write_failed", output)
        self.assertIn("LAST_ADMIN_PROTECTED", output)
        self.assertNotIn("secret-target", output)
        self.assertNotIn("member-id", output)

    async def test_access_routes_enforce_headers_and_no_store_without_database(self) -> None:
        with patch.dict(os.environ, {}):
            os.environ.pop("HUAMEI_MYSQL_URL", None)
            app = create_app()
        request_id = str(uuid4())
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as client:
            response = await client.get("/tenant/workspace", headers={"X-Request-ID": request_id})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers["X-Request-ID"], request_id)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

            forbidden = await client.post(
                "/tenant/auth/login", content=b"{}",
                headers={"Origin": "https://other.example", "Content-Type": "application/json"},
            )
            self.assertEqual((forbidden.status_code, forbidden.json()["code"]), (403, "FORBIDDEN_ORIGIN"))

            unsupported = await client.post(
                "/tenant/auth/login", content=b"{}", headers={"Content-Type": "text/plain"},
            )
            self.assertEqual(
                (unsupported.status_code, unsupported.json()["code"]),
                (415, "UNSUPPORTED_MEDIA_TYPE"),
            )