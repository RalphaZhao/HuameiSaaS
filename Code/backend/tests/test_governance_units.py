from datetime import UTC, datetime, timedelta, timezone
from unittest import TestCase
from uuid import uuid4

from pydantic import ValidationError

from app.models.governance import EffectivePermissionCheckInput, GrantDraft, RolePreviewRequest
from app.services.grant_common import grant_status, scope_covers, utc_naive
from app.services.tenancy_rules import TENANT_ADMIN_ACTIONS


class GovernanceUnitTests(TestCase):
    def test_camel_surface_and_scope_contracts(self) -> None:
        tenant_id = uuid4()
        preview = RolePreviewRequest.model_validate({
            "roleId": None, "code": "custom", "name": "自定义", "description": "",
            "surface": "tenantCustom", "tenantId": str(tenant_id),
            "actionCodes": ["tenant.member.read"], "version": 0,
        })
        self.assertEqual(preview.surface, "tenant_custom")
        self.assertEqual(preview.tenant_id, tenant_id)
        with self.assertRaises(ValidationError):
            GrantDraft.model_validate({
                "roleId": str(uuid4()), "scopeType": "department", "organizationId": str(uuid4()),
                "storeId": None, "departmentId": str(uuid4()),
                "startsAt": datetime.now(UTC).isoformat(),
                "endsAt": (datetime.now(UTC) + timedelta(days=1)).isoformat(), "basis": "测试",
            })
        with self.assertRaises(ValidationError):
            EffectivePermissionCheckInput.model_validate({
                "actionCode": "tenant.member.read", "scopeType": "tenant",
            })

    def test_scope_cover_and_timed_status_rules(self) -> None:
        now = datetime(2026, 12, 9, 0, 0, 0)
        tenant_grant = {"scope_type": "tenant"}
        self.assertTrue(scope_covers(tenant_grant, "department", str(uuid4()), str(uuid4()), str(uuid4())))
        department_grant = {
            "scope_type": "department", "scope_organization_id": "org",
            "scope_store_id": "store", "scope_department_id": "dept",
        }
        self.assertTrue(scope_covers(department_grant, "department", "org", "store", "dept"))
        self.assertFalse(scope_covers(department_grant, "store", "org", "other", None))
        base = {
            "status": "active", "valid_from": now - timedelta(hours=1),
            "valid_until": now + timedelta(hours=1),
        }
        self.assertEqual(grant_status(base, now), "effective")
        self.assertEqual(grant_status({**base, "valid_from": now + timedelta(hours=1)}, now), "pending")
        self.assertEqual(grant_status({**base, "valid_until": now - timedelta(seconds=1)}, now), "expired")
        self.assertEqual(grant_status({**base, "status": "revoked"}, now), "revoked")

    def test_naive_datetimes_are_explicitly_treated_as_utc(self) -> None:
        naive = datetime(2026, 12, 9, 0, 0, 0)
        self.assertEqual(utc_naive(naive), naive)
        offset = datetime(2026, 12, 9, 8, 0, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(utc_naive(offset), datetime(2026, 12, 9, 0, 0, 0))
        boundary = datetime(2026, 12, 9, 0, 0, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(utc_naive(boundary), datetime(2026, 12, 8, 16, 0, 0))

    def test_default_tenant_admin_has_b4_governance_actions(self) -> None:
        self.assertTrue({
            "access.action.read", "access.role.read", "access.role.manage",
            "access.effective.check", "tenant.member.grant.read", "tenant.member.grant.manage",
        } <= set(TENANT_ADMIN_ACTIONS))