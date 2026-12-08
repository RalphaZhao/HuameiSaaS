import asyncio
import hashlib
import json
import os
import secrets
from contextlib import AsyncExitStack
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from app.cli import (
    assign_platform_role,
    create_platform_account,
    issue_tenant_invitation,
    migrate,
)
from app.database import Database
from app.database.migration import _validate_original_tables
from app.main import create_app
from app.models.tenants import OnboardingRequest
from app.services.tenancy_rules import canonical_request_digest


TEST_URL = os.getenv("HUAMEI_TEST_MYSQL_URL")
ORIGIN = "http://127.0.0.1:5173"
EXPECTED_TABLES = {
    "permission_actions", "platform_roles", "platform_role_actions", "tenants",
    "platform_account_role_bindings", "tenant_organizations", "tenant_stores",
    "tenant_departments", "tenant_members", "tenant_roles", "tenant_role_actions",
    "tenant_member_grants", "tenant_invitations", "platform_idempotency_records",
    "audit_events", "schema_migrations", "tenant_sessions", "tenant_login_limits",
    "tenant_idempotency_keys", "tenant_invitation_outbox", "role_versions",
    "role_version_actions", "access_role_revision_previews", "security_policies",
    "reauth_challenges", "password_recovery_requests", "export_jobs", "recovery_outbox",
}

PLATFORM_MEMBER_READ = "platform.tenant.member.read"
TENANT_MEMBER_READ = "tenant.member.read"
B3_MANAGE_ACTIONS = {
    "tenant.workspace.read", "tenant.overview.read", "tenant.organization.read",
    "tenant.organization.create", "tenant.organization.manage", "tenant.store.read", "tenant.store.manage",
    "tenant.department.read", "tenant.department.manage", "tenant.member.create",
    "tenant.member.update", "tenant.member.status", "tenant.member.scope",
    "tenant.member.invitation",
}
B3_READ_ACTIONS = {
    "tenant.workspace.read", "tenant.overview.read", "tenant.organization.read",
    "tenant.store.read", "tenant.department.read",
}
B4_GRANT_ACTIONS = {"tenant.member.grant.read", "tenant.member.grant.manage"}
B4_ROLE_ACTIONS = {"access.action.read", "access.role.read"}
B5_PLATFORM_ADMIN = {"platform.security.policy.read", "platform.security.policy.manage", "platform.session.manage", "platform.audit.read", "platform.audit.export", "platform.recovery.manage", "tenant.security.policy.read", "tenant.security.policy.manage", "tenant.session.manage", "tenant.audit.read", "tenant.audit.export", "tenant.recovery.manage"}
B5_PLATFORM_OPERATOR = {
    "platform.security.policy.read", "platform.session.manage", "platform.audit.read",
    "tenant.security.policy.read", "tenant.audit.read",
}
B5_PLATFORM_READ = {
    "platform.security.policy.read", "platform.audit.read",
    "tenant.security.policy.read", "tenant.audit.read",
}
B5_TENANT_ADMIN = {"tenant.security.policy.read", "tenant.security.policy.manage", "tenant.session.manage", "tenant.audit.read", "tenant.audit.export", "tenant.recovery.manage"}
B4_PLATFORM_ADMIN = B4_ROLE_ACTIONS | {"access.role.manage", "access.effective.check", "platform.account.read", "platform.account.manage"} | B4_GRANT_ACTIONS
B4_PLATFORM_OPERATOR = B4_PLATFORM_ADMIN - {"platform.account.manage"}
B4_PLATFORM_READ = B4_ROLE_ACTIONS | {"platform.account.read", "access.effective.check"}
PLATFORM_ROLE_ACTION_SETS = {
    "platform_admin": {
        "platform.tenant.onboard", "platform.tenant.read_all", "platform.tenant.read",
        "platform.tenant.update", "platform.tenant.status", PLATFORM_MEMBER_READ,
        "tenant.member.read", "tenant.member.manage", "tenant.role.read",
        "tenant.role.manage", "tenant.invitation.issue", "platform.overview.read",
        *B3_MANAGE_ACTIONS, *B4_PLATFORM_ADMIN, *B5_PLATFORM_ADMIN,
    },
    "platform_operator": {
        "platform.tenant.onboard", "platform.tenant.read", "platform.tenant.update",
        "platform.tenant.status", PLATFORM_MEMBER_READ, "tenant.member.read",
        "tenant.role.read", "tenant.invitation.issue", "platform.overview.read",
        *B3_MANAGE_ACTIONS, *B4_PLATFORM_OPERATOR, *B5_PLATFORM_OPERATOR,
    },
    "platform_viewer": {
        "platform.tenant.read", PLATFORM_MEMBER_READ, "tenant.member.read", "tenant.role.read",
        "platform.overview.read", *B3_READ_ACTIONS, *B4_PLATFORM_READ, *B5_PLATFORM_READ,
    },
    "platform_auditor": {
        "platform.tenant.read_all", "platform.tenant.read", PLATFORM_MEMBER_READ,
        "tenant.member.read", "tenant.role.read", "platform.overview.read", *B3_READ_ACTIONS,
        *B4_PLATFORM_READ, *B5_PLATFORM_READ,
    },
}
TENANT_ADMIN_ACTION_SET = {
    TENANT_MEMBER_READ, "tenant.member.manage", "tenant.role.read", "tenant.role.manage",
    "tenant.invitation.issue", *B3_MANAGE_ACTIONS,
    *B4_ROLE_ACTIONS, "access.role.manage", "access.effective.check", *B4_GRANT_ACTIONS, *B5_TENANT_ADMIN,
}
HISTORICAL_MIGRATION_CHECKSUMS = {
    "001": "45d936d14e193b966fb363ad1cb492f085dcae0c757971b1212a4e7f857689ec",
    "002": "f23860f4f8b91b0c9539633b4841330da31b4de4411ed3451f3fed84ddd08c7c",
    "003": "79a349c69a58d5632a41f684803eaf051369382b71c60e7c3eb8dd4a87ab5ded",
}


@skipUnless(TEST_URL, "设置 HUAMEI_TEST_MYSQL_URL 以在专用 MySQL 测试库执行")
class TenantMySQLTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.database = Database(TEST_URL)
        migrate(cls.database)

    async def asyncSetUp(self) -> None:
        with patch.dict(os.environ, {
            "HUAMEI_MYSQL_URL": TEST_URL,
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
            "HUAMEI_AUTH_ORIGINS": ORIGIN,
        }):
            self.app = create_app()
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        self.password = secrets.token_urlsafe(24)
        self.username = self.create_account()
        assign_platform_role(self.database, self.username, "platform_operator")

    def create_account(self, *, role: str | None = None) -> str:
        username = "tenant-" + secrets.token_hex(8)
        create_platform_account(self.database, username, "租户集成测试账号", self.password)
        if role:
            assign_platform_role(self.database, username, role)
        return username

    def account_id(self, username: str | None = None) -> str:
        return self.one(
            "SELECT id FROM platform_accounts WHERE username = %s", (username or self.username,),
        )["id"]

    async def client(self, username: str | None = None) -> AsyncClient:
        client = await self.stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=self.app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": ORIGIN, "User-Agent": "Tenant integration client"},
        ))
        response = await client.post("/auth/platform/login", json={
            "username": username or self.username, "password": self.password,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return client

    def payload(self, label: str | None = None) -> dict:
        suffix = label or secrets.token_hex(6)
        return {
            "tenant": {
                "code": f"TENANT-{suffix}", "name": f"测试租户 {suffix}",
                "legalName": f"测试主体 {suffix}", "subjectIdentifier": f"SUBJECT-{suffix}",
                "contactName": "张三", "contactPhone": "13800000000",
                "validFrom": "2026-12-01", "validUntil": "2028-12-01",
            },
            "organization": {"code": f"ORG-{suffix}", "name": "初始机构"},
            "store": {
                "code": f"STORE-{suffix}", "name": "初始门店",
                "address": "上海市测试路 1 号", "confirmedBy": "李四",
            },
            "department": {"code": f"DEPT-{suffix}", "name": "初始部门", "scope": "store"},
            "administrator": {
                "username": f"admin-{suffix}", "displayName": "首位管理员", "contact": "13900000000",
            },
        }

    async def onboard(self, client: AsyncClient, payload: dict, key: str | None = None):
        return await client.post(
            "/platform/tenants", json=payload,
            headers={"Idempotency-Key": key or str(uuid4())},
        )

    def one(self, sql: str, parameters: tuple = ()) -> dict:
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def all(self, sql: str, parameters: tuple = ()) -> list[dict]:
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())

    def platform_role_actions(self, role_code: str) -> set[str]:
        rows = self.all(
            "SELECT permission.code FROM platform_roles AS role "
            "JOIN platform_role_actions AS role_action ON role_action.role_id = role.id "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE role.code = %s",
            (role_code,),
        )
        return {row["code"] for row in rows}

    def create_read_only_role(self) -> str:
        role_code = "tenant-read-" + secrets.token_hex(6)
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO platform_roles "
                "(id, code, name, description, version, status, created_at) "
                "VALUES (%s, %s, '只读租户角色', '仅可查看租户资料', 1, 'active', UTC_TIMESTAMP(6))",
                (str(uuid4()), role_code),
            )
            cursor.execute(
                "INSERT INTO platform_role_actions (role_id, action_id) "
                "SELECT role.id, permission.id FROM platform_roles AS role "
                "JOIN permission_actions AS permission ON permission.code = 'platform.tenant.read' "
                "WHERE role.code = %s",
                (role_code,),
            )
        return role_code

    async def test_migration_is_idempotent_and_seeds_required_objects(self) -> None:
        migrate(self.database)
        placeholders = ", ".join(["%s"] * len(EXPECTED_TABLES))
        rows = self.all(
            "SELECT TABLE_NAME FROM information_schema.TABLES "
            f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ({placeholders})",
            tuple(EXPECTED_TABLES),
        )
        self.assertEqual({row["TABLE_NAME"] for row in rows}, EXPECTED_TABLES)
        versions = self.all("SELECT version FROM schema_migrations ORDER BY version")
        self.assertEqual({"001", "002", "003", "004", "005", "006", "007", "008", "009", "010", "011", "012", "013", "014", "015"}, {row["version"] for row in versions})
        stored_checksums = {
            row["version"]: row["checksum"]
            for row in self.all("SELECT version, checksum FROM schema_migrations")
        }
        for version, checksum in HISTORICAL_MIGRATION_CHECKSUMS.items():
            self.assertEqual(stored_checksums[version], checksum)
        self.assertIsNotNone(self.one(
            "SELECT id FROM platform_roles WHERE code = 'platform_operator' AND status = 'active'",
        ))
        action_count = self.one(
            "SELECT COUNT(*) AS total FROM permission_actions "
            "WHERE code IN ('platform.tenant.onboard', 'platform.tenant.update', %s)",
            (PLATFORM_MEMBER_READ,),
        )
        self.assertEqual(action_count["total"], 3)
        for role_code, expected in PLATFORM_ROLE_ACTION_SETS.items():
            self.assertEqual(self.platform_role_actions(role_code), expected, role_code)
        self.assertEqual(self.one(
            "SELECT COUNT(*) AS total FROM tenant_role_actions AS role_action "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE permission.code = %s",
            (PLATFORM_MEMBER_READ,),
        )["total"], 0)

    async def test_existing_first_batch_tables_match_001_contract(self) -> None:
        with self.database.transaction() as connection, connection.cursor() as cursor:
            _validate_original_tables(cursor, require_all=True, allow_additive=True)
        versions = self.all("SELECT version FROM schema_migrations ORDER BY version")
        self.assertEqual([row["version"] for row in versions], ["001", "002", "003", "004", "005", "006", "007", "008", "009", "010", "011", "012", "013", "014", "015"])

    async def test_004_cleanup_is_idempotent(self) -> None:
        client = await self.client()
        tenant_id = (await self.onboard(client, self.payload())).json()["tenantId"]
        role = self.one(
            "SELECT id FROM tenant_roles WHERE tenant_id = %s AND code = 'tenant_admin'",
            (tenant_id,),
        )
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "DELETE role_action FROM tenant_role_actions AS role_action "
                "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
                "WHERE role_action.tenant_id = %s AND role_action.role_id = %s "
                "AND permission.code = 'tenant.member.read'",
                (tenant_id, role["id"]),
            )
            cursor.execute(
                "INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id) "
                "SELECT %s, %s, permission.id FROM permission_actions AS permission "
                "WHERE permission.code = 'platform.tenant.member.read'",
                (tenant_id, role["id"]),
            )
        migration_sql = Path('app/database/migrations/004_tenant_member_read_cleanup.sql').read_text(encoding='utf-8')
        for _ in range(2):
            with self.database.transaction() as connection, connection.cursor() as cursor:
                for statement in migration_sql.split(';'):
                    if statement.strip():
                        cursor.execute(statement)
        rows = self.all(
            "SELECT permission.code FROM tenant_role_actions AS role_action "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE role_action.tenant_id = %s AND role_action.role_id = %s",
            (tenant_id, role["id"]),
        )
        self.assertEqual({row["code"] for row in rows}, TENANT_ADMIN_ACTION_SET)
        self.assertNotIn(PLATFORM_MEMBER_READ, {row["code"] for row in rows})
        for role_code, expected in PLATFORM_ROLE_ACTION_SETS.items():
            self.assertEqual(self.platform_role_actions(role_code), expected, role_code)

    async def test_onboarding_idempotency_conflict_and_audit(self) -> None:
        client = await self.client()
        self.assertTrue((await client.get("/platform/capabilities")).json()["canOnboardTenants"])
        payload = self.payload()
        key = str(uuid4())
        request_id = str(uuid4())
        response = await client.post(
            "/platform/tenants", json=payload,
            headers={"Idempotency-Key": key, "X-Request-ID": request_id},
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.headers["X-Request-ID"], request_id)
        result = response.json()
        tenant_id = result["tenantId"]

        tenant = self.one("SELECT status, version FROM tenants WHERE id = %s", (tenant_id,))
        self.assertEqual((tenant["status"], tenant["version"]), ("pending", 1))
        counts = self.one(
            "SELECT "
            "(SELECT COUNT(*) FROM tenant_organizations WHERE tenant_id = %s) AS organizations, "
            "(SELECT COUNT(*) FROM tenant_stores WHERE tenant_id = %s) AS stores, "
            "(SELECT COUNT(*) FROM tenant_departments WHERE tenant_id = %s) AS departments",
            (tenant_id, tenant_id, tenant_id),
        )
        self.assertEqual(counts, {"organizations": 1, "stores": 1, "departments": 1})
        member = self.one(
            "SELECT status FROM tenant_members WHERE id = %s", (result["memberId"],),
        )
        self.assertEqual(member["status"], "invited")
        role = self.one(
            "SELECT id FROM tenant_roles WHERE tenant_id = %s AND code = 'tenant_admin'", (tenant_id,),
        )
        self.assertIsNotNone(role)
        role_action_rows = self.all(
            "SELECT permission.code FROM tenant_role_actions AS role_action "
            "JOIN permission_actions AS permission ON permission.id = role_action.action_id "
            "WHERE role_action.tenant_id = %s AND role_action.role_id = %s",
            (tenant_id, role["id"]),
        )
        tenant_admin_codes = {row["code"] for row in role_action_rows}
        self.assertEqual(tenant_admin_codes, TENANT_ADMIN_ACTION_SET)
        self.assertNotIn(PLATFORM_MEMBER_READ, tenant_admin_codes)
        grant = self.one(
            "SELECT status FROM tenant_member_grants WHERE tenant_id = %s AND member_id = %s",
            (tenant_id, result["memberId"]),
        )
        self.assertEqual(grant["status"], "active")
        binding = self.one(
            "SELECT id FROM platform_account_role_bindings WHERE tenant_id = %s AND account_id = "
            "(SELECT id FROM platform_accounts WHERE username = %s)",
            (tenant_id, self.username),
        )
        self.assertIsNotNone(binding)
        invitation = self.one(
            "SELECT status, token_hash FROM tenant_invitations WHERE id = %s",
            (result["invitationId"],),
        )
        self.assertEqual(invitation["status"], "pending_delivery")
        self.assertIsNone(invitation["token_hash"])
        audit = self.one(
            "SELECT request_id, outcome FROM audit_events "
            "WHERE tenant_id = %s AND action = 'tenant.onboard'",
            (tenant_id,),
        )
        self.assertEqual((audit["request_id"], audit["outcome"]), (request_id, "success"))
        expected_digest = canonical_request_digest(OnboardingRequest.model_validate(payload))
        record = self.one(
            "SELECT status, request_digest FROM platform_idempotency_records "
            "WHERE idempotency_key = %s",
            (key,),
        )
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["request_digest"], expected_digest)

        replay = await self.onboard(client, payload, key)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), result)
        conflict_payload = self.payload()
        conflict_payload["tenant"]["name"] = "不同请求"
        conflict = await self.onboard(client, conflict_payload, key)
        self.assertEqual((conflict.status_code, conflict.json()["code"]), (409, "IDEMPOTENCY_CONFLICT"))
        same_code = self.payload()
        same_code["tenant"]["code"] = payload["tenant"]["code"]
        duplicate = await self.onboard(client, same_code)
        self.assertEqual((duplicate.status_code, duplicate.json()["code"]), (409, "TENANT_CONFLICT"))

        actor_id = self.account_id()
        conflict_audit = self.one(
            "SELECT actor_account_id, target_type, target_id, action, outcome, reason, "
            "request_id, happened_at FROM audit_events WHERE request_id = %s",
            (conflict.headers["X-Request-ID"],),
        )
        self.assertEqual(conflict_audit["actor_account_id"], actor_id)
        self.assertEqual(conflict_audit["target_type"], "idempotency_key")
        self.assertEqual(conflict_audit["target_id"], key)
        self.assertEqual(conflict_audit["action"], "tenant.onboard")
        self.assertEqual(conflict_audit["outcome"], "conflict")
        self.assertEqual(conflict_audit["reason"], "IDEMPOTENCY_CONFLICT")
        self.assertEqual(conflict_audit["request_id"], conflict.headers["X-Request-ID"])
        self.assertIsNotNone(conflict_audit["happened_at"])
        duplicate_audit = self.one(
            "SELECT actor_account_id, target_type, target_id, action, outcome, reason, "
            "request_id, happened_at FROM audit_events WHERE request_id = %s",
            (duplicate.headers["X-Request-ID"],),
        )
        self.assertEqual(duplicate_audit["actor_account_id"], actor_id)
        self.assertEqual(duplicate_audit["target_type"], "tenant_code")
        self.assertEqual(duplicate_audit["target_id"], payload["tenant"]["code"].upper())
        self.assertEqual(duplicate_audit["action"], "tenant.onboard")
        self.assertEqual(duplicate_audit["outcome"], "failed")
        self.assertEqual(duplicate_audit["reason"], "TENANT_CONFLICT")
        self.assertEqual(duplicate_audit["request_id"], duplicate.headers["X-Request-ID"])
        self.assertIsNotNone(duplicate_audit["happened_at"])

        detail = await client.get(f"/platform/tenants/{tenant_id}")
        self.assertEqual(detail.status_code, 200, detail.text)
        body = detail.json()
        self.assertEqual(body["members"][0]["invitation"]["status"], "pending_delivery")
        self.assertTrue(body["members"][0]["invitation"]["expiresAt"].endswith("Z"))
        self.assertTrue(body["permissions"]["canUpdate"])
        self.assertTrue(body["permissions"]["canChangeStatus"])
        self.assertTrue(body["permissions"]["canReadMembers"])

    async def test_concurrent_idempotency_returns_one_create_and_one_replay(self) -> None:
        first = await self.client()
        second = await self.client()
        payload = self.payload()
        key = str(uuid4())
        responses = await asyncio.gather(
            self.onboard(first, payload, key), self.onboard(second, payload, key),
        )
        self.assertCountEqual([response.status_code for response in responses], [201, 200])
        self.assertEqual(responses[0].json(), responses[1].json())

    async def test_two_accounts_cannot_read_or_modify_each_other(self) -> None:
        other_name = self.create_account(role="platform_operator")
        first = await self.client()
        second = await self.client(other_name)
        first_payload = self.payload()
        payload_code = first_payload["tenant"]["code"]
        first_tenant = (await self.onboard(first, first_payload)).json()["tenantId"]
        second_tenant = (await self.onboard(second, self.payload())).json()["tenantId"]

        first_rows = (await first.get("/platform/tenants?pageSize=100")).json()["items"]
        second_rows = (await second.get("/platform/tenants?pageSize=100")).json()["items"]
        self.assertIn(first_tenant, {row["id"] for row in first_rows})
        self.assertNotIn(second_tenant, {row["id"] for row in first_rows})
        self.assertIn(second_tenant, {row["id"] for row in second_rows})
        self.assertNotIn(first_tenant, {row["id"] for row in second_rows})
        search = (await first.get("/platform/tenants?q=" + payload_code.lower())).json()["items"]
        self.assertIn(first_tenant, {row["id"] for row in search})
        self.assertEqual((await first.get(f"/platform/tenants/{second_tenant}")).status_code, 404)
        update = await first.patch(f"/platform/tenants/{second_tenant}", json={
            "version": 1, "legalName": "越权修改", "subjectIdentifier": "NO",
            "contactName": "无", "contactPhone": "1", "validFrom": "2026-12-01",
            "validUntil": "2027-12-01",
        })
        self.assertEqual((update.status_code, update.json()["code"]), (404, "TENANT_NOT_FOUND"))
        denied_audit = self.one(
            "SELECT actor_account_id, target_id, action, outcome, reason, request_id, happened_at "
            "FROM audit_events WHERE request_id = %s",
            (update.headers["X-Request-ID"],),
        )
        self.assertEqual(denied_audit["actor_account_id"], self.account_id())
        self.assertEqual(denied_audit["target_id"], second_tenant)
        self.assertEqual(denied_audit["action"], "tenant.update")
        self.assertEqual(denied_audit["outcome"], "denied")
        self.assertEqual(denied_audit["reason"], "TENANT_NOT_FOUND")
        self.assertEqual(denied_audit["request_id"], update.headers["X-Request-ID"])
        self.assertIsNotNone(denied_audit["happened_at"])

        roleless = self.create_account()
        roleless_client = await self.client(roleless)
        self.assertFalse((await roleless_client.get("/platform/capabilities")).json()["canOnboardTenants"])
        self.assertEqual((await roleless_client.get("/platform/tenants")).json()["items"], [])
        forbidden = await roleless_client.post(
            "/platform/tenants", json=self.payload(), headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual((forbidden.status_code, forbidden.json()["code"]), (403, "FORBIDDEN"))
        forbidden_audit = self.one(
            "SELECT actor_account_id, target_type, target_id, action, outcome, reason, "
            "request_id, happened_at FROM audit_events WHERE request_id = %s",
            (forbidden.headers["X-Request-ID"],),
        )
        self.assertEqual(forbidden_audit["actor_account_id"], self.account_id(roleless))
        self.assertEqual(forbidden_audit["target_type"], "tenant_code")
        self.assertEqual(forbidden_audit["action"], "tenant.onboard")
        self.assertEqual(forbidden_audit["outcome"], "denied")
        self.assertEqual(forbidden_audit["reason"], "FORBIDDEN")
        self.assertIsNotNone(forbidden_audit["happened_at"])

        memberless_name = self.create_account()
        memberless_role = self.create_read_only_role()
        assign_platform_role(
            self.database, memberless_name, memberless_role,
            self.one("SELECT code FROM tenants WHERE id = %s", (first_tenant,))["code"],
        )
        memberless_client = await self.client(memberless_name)
        memberless_detail = await memberless_client.get(f"/platform/tenants/{first_tenant}")
        self.assertEqual(memberless_detail.status_code, 200, memberless_detail.text)
        self.assertEqual(memberless_detail.json()["members"], [])
        self.assertFalse(memberless_detail.json()["permissions"]["canReadMembers"])

    async def test_version_status_matrix_and_business_audit(self) -> None:
        client = await self.client()
        payload = self.payload()
        tenant_id = (await self.onboard(client, payload)).json()["tenantId"]
        other_payload = self.payload()
        other_tenant_id = (await self.onboard(client, other_payload)).json()["tenantId"]
        fields = {
            "legalName": "更新后的主体", "subjectIdentifier": payload["tenant"]["subjectIdentifier"],
            "contactName": "王五", "contactPhone": "13600000000",
            "validFrom": payload["tenant"]["validFrom"], "validUntil": payload["tenant"]["validUntil"],
        }
        stale = await client.patch(f"/platform/tenants/{tenant_id}", json={**fields, "version": 99})
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "VERSION_CONFLICT"))
        updated = await client.patch(f"/platform/tenants/{tenant_id}", json={**fields, "version": 1})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["tenant"]["version"], 2)
        self.assertEqual(updated.json()["tenant"]["contactName"], "王五")

        duplicate_subject = await client.patch(f"/platform/tenants/{tenant_id}", json={
            **fields, "version": 2,
            "subjectIdentifier": other_payload["tenant"]["subjectIdentifier"],
        })
        self.assertEqual(
            (duplicate_subject.status_code, duplicate_subject.json()["code"]),
            (409, "TENANT_CONFLICT"),
        )

        stale_status = await client.post(f"/platform/tenants/{tenant_id}/status", json={
            "version": 1, "status": "active", "reason": "旧版本",
        })
        self.assertEqual((stale_status.status_code, stale_status.json()["code"]), (409, "VERSION_CONFLICT"))
        invalid = await client.post(f"/platform/tenants/{tenant_id}/status", json={
            "version": 2, "status": "exited", "reason": "非法直达",
        })
        active = await client.post(f"/platform/tenants/{tenant_id}/status", json={
            "version": 2, "status": "active", "reason": "开始试用",
        })
        self.assertEqual((invalid.status_code, invalid.json()["code"]), (409, "INVALID_TRANSITION"))
        self.assertEqual(active.status_code, 200, active.text)
        self.assertEqual(active.json()["tenant"]["version"], 3)
        disabled = await client.post(f"/platform/tenants/{tenant_id}/status", json={
            "version": 3, "status": "disabled", "reason": "暂停服务",
        })
        exited = await client.post(f"/platform/tenants/{tenant_id}/status", json={
            "version": 4, "status": "exited", "reason": "完成退出",
        })
        terminal = await client.post(f"/platform/tenants/{tenant_id}/status", json={
            "version": 5, "status": "active", "reason": "终态恢复",
        })
        self.assertEqual(disabled.status_code, 200)
        self.assertEqual(exited.status_code, 200)
        self.assertEqual((terminal.status_code, terminal.json()["code"]), (409, "INVALID_TRANSITION"))
        success_audit = self.all(
            "SELECT reason, before_data, after_data FROM audit_events "
            "WHERE tenant_id = %s AND action = 'tenant.status.change' AND outcome = 'success'",
            (tenant_id,),
        )
        successes = {
            row["reason"]: (
                json.loads(row["before_data"])["status"],
                json.loads(row["after_data"])["status"],
            )
            for row in success_audit
        }
        self.assertEqual(successes, {
            "开始试用": ("pending", "active"),
            "暂停服务": ("active", "disabled"),
            "完成退出": ("disabled", "exited"),
        })

        actor_id = self.account_id()
        failure_expectations = (
            (stale, "conflict", "VERSION_CONFLICT"),
            (duplicate_subject, "failed", "TENANT_CONFLICT"),
            (stale_status, "conflict", "VERSION_CONFLICT"),
            (invalid, "rejected", "INVALID_TRANSITION"),
            (terminal, "rejected", "INVALID_TRANSITION"),
        )
        for response, outcome, reason_prefix in failure_expectations:
            audit = self.one(
                "SELECT actor_account_id, tenant_id, target_type, target_id, action, outcome, "
                "reason, request_id, happened_at, before_data FROM audit_events WHERE request_id = %s",
                (response.headers["X-Request-ID"],),
            )
            self.assertEqual(audit["actor_account_id"], actor_id)
            self.assertEqual(audit["tenant_id"], tenant_id)
            self.assertEqual(audit["target_type"], "tenant")
            self.assertEqual(audit["target_id"], tenant_id)
            self.assertEqual(audit["outcome"], outcome)
            self.assertTrue(audit["reason"].startswith(reason_prefix))
            self.assertEqual(audit["request_id"], response.headers["X-Request-ID"])
            self.assertIsNotNone(audit["happened_at"])
            self.assertIsNotNone(audit["before_data"])
        self.assertEqual(
            self.one("SELECT id FROM tenants WHERE id = %s", (other_tenant_id,))["id"],
            other_tenant_id,
        )

    async def test_invitation_cli_returns_token_but_database_stores_digest(self) -> None:
        client = await self.client()
        result = (await self.onboard(client, self.payload())).json()
        metadata, token = issue_tenant_invitation(
            self.database, result["invitationId"], "测试通知人",
        )
        self.assertEqual(metadata["invitationId"], result["invitationId"])
        self.assertGreaterEqual(len(token), 43)
        invitation = self.one(
            "SELECT status, token_hash, issued_at, delivery_note FROM tenant_invitations WHERE id = %s",
            (result["invitationId"],),
        )
        self.assertEqual(invitation["status"], "pending")
        self.assertEqual(invitation["token_hash"], hashlib.sha256(token.encode()).digest())
        self.assertEqual(len(invitation["token_hash"]), 32)
        self.assertEqual(invitation["delivery_note"], "测试通知人")
        self.assertNotIn(token.encode(), repr(invitation).encode())
        audit = self.one(
            "SELECT outcome FROM audit_events WHERE action = 'tenant.invitation.issue' "
            "AND target_id = %s",
            (result["invitationId"],),
        )
        self.assertEqual(audit["outcome"], "success")
