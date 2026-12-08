import os
import secrets
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from app.cli import assign_platform_role, create_platform_account, issue_tenant_invitation, migrate
from app.database import Database
from app.main import create_app


TEST_URL = os.getenv("HUAMEI_TEST_MYSQL_URL")
ORIGIN = "http://127.0.0.1:5173"
PLATFORM_COOKIE = "huamei_session"
TENANT_COOKIE = "huamei_tenant_session"


@skipUnless(TEST_URL, "设置 HUAMEI_TEST_MYSQL_URL 以在专用 MySQL 测试库执行")
class GovernanceMySQLBase(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.database = Database(TEST_URL)
        migrate(cls.database)

    async def asyncSetUp(self) -> None:
        self.delivery_temp = TemporaryDirectory()
        self.addCleanup(self.delivery_temp.cleanup)
        with patch.dict(os.environ, {
            "HUAMEI_MYSQL_URL": TEST_URL,
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
            "HUAMEI_AUTH_ORIGINS": ORIGIN,
            "HUAMEI_INVITATION_DELIVERY_PROVIDER": "controlled",
            "HUAMEI_INVITATION_DELIVERY_DIR": str(Path(self.delivery_temp.name)),
            "HUAMEI_INVITATION_OUTBOX_KEY": "b4-test-key-" + secrets.token_hex(16),
        }):
            self.app = create_app()
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        self.password = "Governance!Pass" + secrets.token_hex(4)
        self.platform_username = "governance-" + secrets.token_hex(6)
        create_platform_account(self.database, self.platform_username, "治理测试管理员", self.password)
        assign_platform_role(self.database, self.platform_username, "platform_admin")
        self.platform = await self.client()
        login = await self.platform.post("/auth/platform/login", json={
            "username": self.platform_username, "password": self.password,
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.platform_account_id = self.one(
            "SELECT id FROM platform_accounts WHERE username = %s", (self.platform_username,),
        )["id"]
        self.tenant_code, self.tenant_id, self.initial_member_id, self.initial_invitation_id = (
            await self.create_tenant("base")
        )
        status = await self.platform.post(f"/platform/tenants/{self.tenant_id}/status", json={
            "version": 1, "status": "active", "reason": "B4 测试启用",
        })
        self.assertEqual(status.status_code, 200, status.text)
        self.role_id = self.one(
            "SELECT id FROM tenant_roles WHERE tenant_id = %s AND code = 'tenant_admin'",
            (self.tenant_id,),
        )["id"]
        self.organization_id = self.one(
            "SELECT id FROM tenant_organizations WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (self.tenant_id,),
        )["id"]
        self.store_id = self.one(
            "SELECT id FROM tenant_stores WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (self.tenant_id,),
        )["id"]
        self.department_id = self.one(
            "SELECT id FROM tenant_departments WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (self.tenant_id,),
        )["id"]
        self.tenant_username = self.one(
            "SELECT username FROM tenant_members WHERE id = %s", (self.initial_member_id,),
        )["username"]
        self.tenant, _ = await self.activate_invitation(self.initial_invitation_id)
        self.tenant_member_id = self.initial_member_id

    async def client(self) -> AsyncClient:
        return await self.stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=self.app), base_url="http://127.0.0.1:8000",
            headers={"Origin": ORIGIN, "User-Agent": "B4 integration client"},
        ))

    def one(self, sql: str, parameters: tuple = ()) -> dict:
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def all(self, sql: str, parameters: tuple = ()) -> list[dict]:
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())

    def payload(self, label: str) -> dict:
        suffix = f"{label}-{secrets.token_hex(5)}"
        return {
            "tenant": {
                "code": f"B4-{suffix}", "name": f"B4 租户 {suffix}",
                "legalName": f"B4 主体 {suffix}", "subjectIdentifier": f"B4-SUBJECT-{suffix}",
                "contactName": "张三", "contactPhone": "13800000000",
                "validFrom": "2026-01-01", "validUntil": "2030-12-31",
            },
            "organization": {"code": f"ORG-{suffix}", "name": "初始机构"},
            "store": {
                "code": f"STORE-{suffix}", "name": "初始门店", "address": "测试地址",
                "confirmedBy": "李四",
            },
            "department": {"code": f"DEPT-{suffix}", "name": "初始部门", "scope": "store"},
            "administrator": {
                "username": f"admin-{suffix}", "displayName": "首位管理员", "contact": "13900000000",
            },
        }

    async def create_tenant(self, label: str) -> tuple[str, str, str, str]:
        payload = self.payload(label)
        response = await self.platform.post(
            "/platform/tenants", json=payload, headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(response.status_code, 201, response.text)
        result = response.json()
        return payload["tenant"]["code"], result["tenantId"], result["memberId"], result["invitationId"]

    async def activate_invitation(self, invitation_id: str) -> tuple[AsyncClient, str]:
        _, token = issue_tenant_invitation(self.database, invitation_id, "B4 测试交付")
        client = await self.client()
        response = await client.post("/tenant/auth/invitations/activate", json={
            "token": token, "password": self.password,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return client, token

    async def create_active_member(
        self, username: str, *, role_id: str | None = None, scope_type: str = "organization",
        store_id: str | None = None, department_id: str | None = None,
    ) -> tuple[str, AsyncClient]:
        role_id = role_id or self.role_id
        response = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/members",
            json={
                "username": username, "displayName": "测试成员", "contact": "13600000000",
                "roleId": role_id, "scopeType": scope_type,
                "organizationId": self.organization_id,
                "storeId": store_id if scope_type in {"store", "department"} else None,
                "departmentId": department_id if scope_type == "department" else None,
                "validUntil": "2030-12-31",
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(response.status_code, 201, response.text)
        result = response.json()
        client, _ = await self.activate_invitation(result["invitation"]["id"])
        return result["member"]["id"], client

    def grant_period(self, *, days_from: int = -1, days_to: int = 30) -> tuple[str, str]:
        start = datetime.now(UTC) + timedelta(days=days_from)
        return start.isoformat(), (start + timedelta(days=days_to)).isoformat()
    async def reauth_proof(
        self, client: AsyncClient, surface: str, action: str, resource_type: str,
        resource_id: str, resource_version: int | None = None,
    ) -> str:
        challenge = await client.post("/auth/reauth/challenges", json={
            "surface": surface, "action": action, "resourceType": resource_type,
            "resourceId": resource_id, "resourceVersion": resource_version,
        })
        self.assertEqual(challenge.status_code, 201, challenge.text)
        verified = await client.post(
            f'/auth/reauth/challenges/{challenge.json()["id"]}/verify',
            json={"challengeId": challenge.json()["id"], "password": self.password},
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        return verified.json()["proof"]
