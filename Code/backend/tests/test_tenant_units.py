import os
from unittest import IsolatedAsyncioTestCase
from contextlib import contextmanager
from unittest.mock import patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_app
from app.models.tenants import OnboardingRequest
from app.services.tenancy_rules import (
    PLATFORM_TENANT_MEMBER_READ, TENANT_ADMIN_ACTIONS, TENANT_MEMBER_READ,
    TENANT_TRANSITIONS, can_transition, canonical_request_digest,
)
from app.services.tenants import TenantService


def onboarding_payload() -> dict:
    return {
        "tenant": {
            "code": " acme-01 ",
            "name": "示例租户",
            "legalName": "示例服务主体有限公司",
            "subjectIdentifier": " 91310000-test ",
            "contactName": "张三",
            "contactPhone": "13800000000",
            "validFrom": "2026-12-01",
            "validUntil": "2027-12-01",
        },
        "organization": {"code": " org-01 ", "name": "示例机构"},
        "store": {
            "code": " store-01 ", "name": "示例门店", "address": "上海市示例路 1 号",
            "confirmedBy": "李四",
        },
        "department": {"code": " dept-01 ", "name": "示例部门", "scope": "organization"},
        "administrator": {"username": " Admin.User ", "displayName": "管理员", "contact": "13900000000"},
    }


class _FakeTenantService:
    def __init__(self) -> None:
        self.last_data: OnboardingRequest | None = None

    def onboard(self, token, idempotency_key, request_id, data):
        self.last_data = data
        from app.models.tenants import OnboardingResult
        return OnboardingResult(
            tenant_id="11111111-1111-4111-8111-111111111111",
            member_id="22222222-2222-4222-8222-222222222222",
            invitation_id="33333333-3333-4333-8333-333333333333",
        ), False

class TenantContractTests(IsolatedAsyncioTestCase):
    def test_request_digest_uses_normalized_codes_and_identifiers(self) -> None:
        first = OnboardingRequest.model_validate(onboarding_payload())
        second_payload = onboarding_payload()
        second_payload["tenant"]["code"] = "ACME-01"
        second_payload["tenant"]["subjectIdentifier"] = "91310000-TEST"
        second_payload["organization"]["code"] = "ORG-01"
        second_payload["store"]["code"] = "STORE-01"
        second_payload["department"]["code"] = "DEPT-01"
        second_payload["administrator"]["username"] = "admin.user"
        second = OnboardingRequest.model_validate(second_payload)

        self.assertEqual(canonical_request_digest(first), canonical_request_digest(second))
        self.assertEqual(len(canonical_request_digest(first)), 32)

    def test_invalid_period_and_extra_fields_are_rejected(self) -> None:
        payload = onboarding_payload()
        payload["tenant"]["validUntil"] = "2026-11-30"
        with self.assertRaises(ValidationError):
            OnboardingRequest.model_validate(payload)
        payload = onboarding_payload()
        payload["unexpected"] = True
        with self.assertRaises(ValidationError):
            OnboardingRequest.model_validate(payload)

    def test_platform_and_tenant_member_read_actions_are_distinct(self) -> None:
        self.assertEqual(PLATFORM_TENANT_MEMBER_READ, "platform.tenant.member.read")
        self.assertEqual(TENANT_MEMBER_READ, "tenant.member.read")
        self.assertIn(TENANT_MEMBER_READ, TENANT_ADMIN_ACTIONS)
        self.assertNotIn(PLATFORM_TENANT_MEMBER_READ, TENANT_ADMIN_ACTIONS)

    def test_failure_audit_database_error_is_safely_ignored(self) -> None:
        class BrokenDatabase:
            @contextmanager
            def transaction(self):
                raise RuntimeError("audit unavailable")
                yield

        with self.assertLogs("app.services.tenants", level="WARNING") as captured:
            TenantService(BrokenDatabase())._record_failure(
                request_id=str(uuid4()), actor_account_id=str(uuid4()), tenant_id=None,
                action="tenant.onboard", target_type="tenant_code", target_id="TEST",
                outcome="failed", reason="TENANT_CONFLICT",
            )
        self.assertIn("failure_audit_write_failed", captured.output[0])

    def test_status_matrix_is_closed_and_terminal(self) -> None:
        self.assertTrue(can_transition("pending", "active"))
        self.assertTrue(can_transition("restricted", "trial"))
        self.assertTrue(can_transition("disabled", "exited"))
        self.assertFalse(can_transition("exited", "active"))
        self.assertFalse(can_transition("pending", "exited"))
        self.assertEqual(TENANT_TRANSITIONS["exited"], frozenset())

    async def test_onboard_route_accepts_contract_and_returns_camel_case(self) -> None:
        with patch.dict(os.environ, {}):
            os.environ.pop("HUAMEI_MYSQL_URL", None)
            app = create_app()
        fake = _FakeTenantService()
        app.state.tenant_service = fake
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as client:
            response = await client.post(
                "/platform/tenants", json=onboarding_payload(),
                headers={"Idempotency-Key": str(uuid4())},
            )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(set(response.json()), {"tenantId", "memberId", "invitationId"})
        self.assertIsNotNone(fake.last_data)
        self.assertEqual(fake.last_data.tenant.code, "acme-01")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
    async def test_route_headers_origin_json_and_request_id_contract(self) -> None:
        with patch.dict(os.environ, {}):
            os.environ.pop("HUAMEI_MYSQL_URL", None)
            app = create_app()
        request_id = str(uuid4())
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as client:
            response = await client.get("/platform/capabilities", headers={"X-Request-ID": request_id})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers["X-Request-ID"], request_id)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

            response = await client.post(
                "/platform/tenants", content=b"{}",
                headers={"Origin": "https://other.example", "Content-Type": "application/json"},
            )
            self.assertEqual((response.status_code, response.json()["code"]), (403, "FORBIDDEN_ORIGIN"))
            self.assertEqual(response.headers["Cache-Control"], "no-store")

            response = await client.post(
                "/platform/tenants", content=b"{}",
                headers={"Content-Type": "text/plain"},
            )
            self.assertEqual((response.status_code, response.json()["code"]), (415, "UNSUPPORTED_MEDIA_TYPE"))

            app.state.tenant_service = object()
            response = await client.post(
                "/platform/tenants", json=onboarding_payload(),
                headers={"Idempotency-Key": "not-a-uuid"},
            )
            self.assertEqual((response.status_code, response.json()["code"]), (422, "VALIDATION_ERROR"))
            self.assertIn("X-Request-ID", response.headers)