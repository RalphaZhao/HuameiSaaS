import asyncio
import json
import os
import secrets
import threading
import time
from datetime import UTC, datetime
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from app.cli import (
    assign_platform_role, assign_tenant_admin_scope, create_platform_account,
    export_tenant_invitation_token, issue_tenant_invitation, migrate,
    retry_invitation_outbox,
)
from app.database import Database
from app.main import create_app
from app.services.access import AccessError


TEST_URL = os.getenv("HUAMEI_TEST_MYSQL_URL")
ORIGIN = "http://127.0.0.1:5173"
PLATFORM_COOKIE = "huamei_session"
TENANT_COOKIE = "huamei_tenant_session"


@skipUnless(TEST_URL, "设置 HUAMEI_TEST_MYSQL_URL 以在专用 MySQL 测试库执行")
class TenantAccessMySQLTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.database = Database(TEST_URL)
        migrate(cls.database)

    async def asyncSetUp(self) -> None:
        self.delivery_temp = TemporaryDirectory()
        self.addCleanup(self.delivery_temp.cleanup)
        self.delivery_dir = Path(self.delivery_temp.name)
        with patch.dict(os.environ, {
            "HUAMEI_MYSQL_URL": TEST_URL,
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
            "HUAMEI_AUTH_ORIGINS": ORIGIN,
            "HUAMEI_INVITATION_DELIVERY_DIR": str(self.delivery_dir),
            "HUAMEI_INVITATION_DELIVERY_PROVIDER": "controlled",
            "HUAMEI_INVITATION_OUTBOX_KEY": "b3-test-outbox-key-" + secrets.token_hex(16),
        }):
            self.app = create_app()
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        self.password = "TenantPass!" + secrets.token_hex(6)
        self.platform_username = "tenant-access-" + secrets.token_hex(6)
        create_platform_account(self.database, self.platform_username, "租户访问测试", self.password)
        assign_platform_role(self.database, self.platform_username, "platform_operator")
        self.platform = await self.client()
        login = await self.platform.post("/auth/platform/login", json={
            "username": self.platform_username, "password": self.password,
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.platform_account_id = self.one(
            "SELECT id FROM platform_accounts WHERE username = %s", (self.platform_username,),
        )["id"]
        result, payload = await self.create_tenant("base")
        self.tenant_id = result["tenantId"]
        self.initial_member_id = result["memberId"]
        self.initial_invitation_id = result["invitationId"]
        self.tenant_code = payload["tenant"]["code"]
        role = self.one(
            "SELECT id FROM tenant_roles WHERE tenant_id = %s AND code = 'tenant_admin'",
            (self.tenant_id,),
        )
        self.role_id = role["id"]
        self.initial_org_id = self.one(
            "SELECT id FROM tenant_organizations WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (self.tenant_id,),
        )["id"]
        self.initial_store_id = self.one(
            "SELECT id FROM tenant_stores WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (self.tenant_id,),
        )["id"]
        self.initial_department_id = self.one(
            "SELECT id FROM tenant_departments WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (self.tenant_id,),
        )["id"]
        status = await self.platform.post(f"/platform/tenants/{self.tenant_id}/status", json={
            "version": 1, "status": "active", "reason": "B3 测试启用",
        })
        self.assertEqual(status.status_code, 200, status.text)
        _, token = issue_tenant_invitation(self.database, result["invitationId"], "测试交付")
        self.tenant = await self.client()
        activation = await self.tenant.post("/tenant/auth/invitations/activate", json={
            "token": token, "password": self.password,
        })
        self.assertEqual(activation.status_code, 200, activation.text)
        self.assertTrue(self.one(
            "SELECT password_hash FROM tenant_members WHERE id = %s", (self.initial_member_id,),
        )["password_hash"].startswith("$argon2id$"))

    async def client(self) -> AsyncClient:
        return await self.stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=self.app), base_url="http://127.0.0.1:8000",
            headers={"Origin": ORIGIN, "User-Agent": "B3 integration client"},
        ))

    def invitation_token(self, invitation_id: str) -> str:
        return export_tenant_invitation_token(
            self.database, self.app.state.settings, invitation_id,
        )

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
                "code": f"ACCESS-{suffix}", "name": f"访问租户 {suffix}",
                "legalName": f"访问主体 {suffix}", "subjectIdentifier": f"ACCESS-SUBJECT-{suffix}",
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

    async def create_tenant(self, label: str) -> tuple[dict, dict]:
        payload = self.payload(label)
        response = await self.platform.post(
            "/platform/tenants", json=payload, headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json(), payload

    async def activate_invitation(self, invitation_id: str, password: str | None = None) -> tuple[AsyncClient, str]:
        _, token = issue_tenant_invitation(self.database, invitation_id, "测试交付")
        client = await self.client()
        response = await client.post("/tenant/auth/invitations/activate", json={
            "token": token, "password": password or self.password,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return client, token

    async def tenant_reauth_proof(
        self, client: AsyncClient, action: str, resource_type: str, resource_id: str,
    ) -> str:
        challenge = await client.post("/auth/reauth/challenges", json={
            "surface": "tenant", "action": action, "resourceType": resource_type,
            "resourceId": resource_id,
        })
        self.assertEqual(challenge.status_code, 201, challenge.text)
        verified = await client.post(
            f'/auth/reauth/challenges/{challenge.json()["id"]}/verify',
            json={"challengeId": challenge.json()["id"], "password": self.password},
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        return verified.json()["proof"]

    async def test_double_cookie_tenant_login_sessions_and_rate_limit(self) -> None:
        combined = await self.client()
        platform_login = await combined.post("/auth/platform/login", json={
            "username": self.platform_username, "password": self.password,
        })
        tenant_login = await combined.post("/tenant/auth/login", json={
            "tenantCode": self.tenant_code.lower(), "username": self.one(
                "SELECT username FROM tenant_members WHERE id = %s", (self.initial_member_id,),
            )["username"], "password": self.password,
        })
        self.assertEqual(platform_login.status_code, 200)
        self.assertEqual(tenant_login.status_code, 200, tenant_login.text)
        self.assertIn(PLATFORM_COOKIE, combined.cookies)
        self.assertIn(TENANT_COOKIE, combined.cookies)
        self.assertEqual((await combined.get("/auth/me")).status_code, 200)
        me = await combined.get("/tenant/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertIn("permissions", me.json())
        sessions = await combined.get("/tenant/auth/sessions")
        self.assertEqual(sessions.status_code, 200)
        self.assertTrue(any(item["current"] for item in sessions.json()["items"]))
        replay = await self.client()
        username = self.one("SELECT username FROM tenant_members WHERE id = %s", (self.initial_member_id,))["username"]
        self.assertEqual((await replay.post("/tenant/auth/login", json={
            "tenantCode": self.tenant_code, "username": username, "password": self.password,
        })).status_code, 200)
        replay_session = (await replay.get("/tenant/auth/sessions")).json()["items"][0]["id"]
        proof = await self.tenant_reauth_proof(
            combined, "tenant.session.revoke", "tenant_session", replay_session,
        )
        revoked = await combined.post(
            f"/tenant/auth/sessions/{replay_session}/revoke", json={"reason": "test revoke"},
            headers={"X-Reauth-Proof": proof},
        )
        self.assertEqual(revoked.status_code, 204)
        self.assertEqual((await replay.get("/tenant/auth/me")).status_code, 401)
        logout = await combined.post("/tenant/auth/logout", json={})
        self.assertEqual(logout.status_code, 204)
        self.assertEqual((await combined.get("/tenant/auth/me")).status_code, 401)
        self.assertEqual((await combined.get("/auth/me")).status_code, 200)

        attacker = await self.client()
        username = self.one("SELECT username FROM tenant_members WHERE id = %s", (self.initial_member_id,))["username"]
        attempts = [
            await attacker.post("/tenant/auth/login", json={
                "tenantCode": self.tenant_code, "username": username, "password": "wrong-password",
            })
            for _ in range(6)
        ]
        self.assertCountEqual([response.status_code for response in attempts[:5]], [401] * 5)
        self.assertEqual((attempts[5].status_code, attempts[5].json()["code"]),
                         (429, "TENANT_LOGIN_RATE_LIMITED"))

    async def test_member_invitation_concurrent_replay_and_digest(self) -> None:
        username = "member-" + secrets.token_hex(5)
        member_payload = {
            "username": username, "displayName": "并发成员", "contact": "13700000000",
            "roleId": self.role_id, "organizationId": self.initial_org_id,
        }
        idempotency_key = str(uuid4())
        response = await self.tenant.post(
            "/tenant/members", json=member_payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        replay_member = await self.tenant.post(
            "/tenant/members", json=member_payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        self.assertEqual(replay_member.status_code, 200, replay_member.text)
        self.assertEqual(replay_member.json()["member"]["id"], body["member"]["id"])
        conflict_member = await self.tenant.post(
            "/tenant/members", json={**member_payload, "displayName": "不同请求"},
            headers={"Idempotency-Key": idempotency_key},
        )
        self.assertEqual(
            (conflict_member.status_code, conflict_member.json()["code"]),
            (409, "IDEMPOTENCY_CONFLICT"),
        )
        invitation_id = body["invitation"]["id"]
        token = self.invitation_token(invitation_id)
        invitation = self.one(
            "SELECT token_hash, status FROM tenant_invitations WHERE id = %s", (invitation_id,),
        )
        self.assertEqual(invitation["status"], "pending")
        self.assertNotEqual(invitation["token_hash"], token.encode())
        lifetime = self.one(
            "SELECT TIMESTAMPDIFF(MINUTE, issued_at, expires_at) AS minutes "
            "FROM tenant_invitations WHERE id = %s", (invitation_id,),
        )["minutes"]
        self.assertGreaterEqual(lifetime, 71 * 60)
        self.assertLessEqual(lifetime, 73 * 60)
        verify = await self.tenant.post("/tenant/auth/invitations/verify", json={"token": token})
        self.assertEqual(verify.status_code, 200, verify.text)

        weak = await self.client()
        weak_response = await weak.post("/tenant/auth/invitations/activate", json={
            "token": token, "password": "weakpass1234",
        })
        self.assertEqual(
            (weak_response.status_code, weak_response.json()["code"]),
            (422, "PASSWORD_POLICY"),
        )
        still_pending = self.one(
            "SELECT status FROM tenant_invitations WHERE id = %s", (invitation_id,),
        )["status"]
        self.assertEqual(still_pending, "pending")

        first, second = await self.client(), await self.client()
        responses = await asyncio.gather(
            first.post("/tenant/auth/invitations/activate", json={"token": token, "password": self.password}),
            second.post("/tenant/auth/invitations/activate", json={"token": token, "password": self.password}),
        )
        self.assertCountEqual([item.status_code for item in responses], [200, 409])
        self.assertEqual(self.one(
            "SELECT COUNT(*) AS total FROM tenant_sessions WHERE tenant_id = %s AND member_id = %s",
            (self.tenant_id, body["member"]["id"]),
        )["total"], 1)
        outbox_before = self.one("SELECT COUNT(*) AS total FROM tenant_invitation_outbox")["total"]
        duplicate = await self.tenant.post("/tenant/members", json=member_payload, headers={
            "Idempotency-Key": str(uuid4()),
        })
        self.assertEqual((duplicate.status_code, duplicate.json()["code"]), (409, "MEMBER_CONFLICT"))
        self.assertEqual(self.one("SELECT COUNT(*) AS total FROM tenant_invitation_outbox")["total"], outbox_before)
        used = await self.tenant.post("/tenant/auth/invitations/activate", json={
            "token": token, "password": self.password,
        })
        self.assertEqual((used.status_code, used.json()["code"]), (409, "INVITATION_USED"))

    async def test_organization_chain_scope_effective_status_and_version(self) -> None:
        organizations = await self.tenant.get("/tenant/organizations")
        self.assertEqual(organizations.status_code, 200)
        self.assertEqual({item["id"] for item in organizations.json()["items"]}, {self.initial_org_id})
        tenant_created_org = await self.tenant.post("/tenant/organizations", json={
            "code": "TENANT-CREATED-" + secrets.token_hex(3), "name": "Tenant Created Org",
        })
        self.assertEqual(tenant_created_org.status_code, 201, tenant_created_org.text)
        tenant_created_org_id = tenant_created_org.json()["id"]
        tenant_list = await self.tenant.get("/tenant/organizations")
        self.assertIn(tenant_created_org_id, {item["id"] for item in tenant_list.json()["items"]})
        second_org = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/organizations",
            json={"code": "SECOND-" + secrets.token_hex(3), "name": "Second Org"},
        )
        self.assertEqual(second_org.status_code, 201, second_org.text)
        second_org_id = second_org.json()["id"]
        tenant_list = await self.tenant.get("/tenant/organizations")
        self.assertIn(second_org_id, {item["id"] for item in tenant_list.json()["items"]})
        self.assertEqual((await self.tenant.get(f"/tenant/organizations/{second_org_id}")).status_code, 200)

        store = await self.tenant.post("/tenant/stores", json={
            "organizationId": self.initial_org_id, "code": "STORE-B3",
            "name": "B3 门店", "address": "上海市测试路 2 号", "confirmedBy": "王五",
        })
        self.assertEqual(store.status_code, 201, store.text)
        store_id = store.json()["id"]
        department = await self.tenant.post("/tenant/departments", json={
            "organizationId": self.initial_org_id, "storeId": store_id,
            "code": "DEPT-B3", "name": "B3 部门", "scope": "store",
        })
        self.assertEqual(department.status_code, 201, department.text)
        invalid_chain = await self.tenant.post("/tenant/departments", json={
            "organizationId": self.initial_org_id, "storeId": str(uuid4()),
            "code": "DEPT-BAD", "name": "错误部门", "scope": "store",
        })
        self.assertEqual(invalid_chain.status_code, 404)
        stale = await self.tenant.patch(f"/tenant/stores/{store_id}", json={
            "version": 99, "organizationId": self.initial_org_id, "code": store.json()["code"],
            "name": "冲突门店", "address": "地址", "confirmedBy": "王五",
        })
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "VERSION_CONFLICT"))
        org_version = organizations.json()["items"][0]["version"]
        disabled = await self.tenant.post(f"/tenant/organizations/{self.initial_org_id}/status", json={
            "version": org_version, "status": "disabled", "reason": "组织停用",
        })
        self.assertEqual(disabled.status_code, 200, disabled.text)
        store_detail = await self.platform.get(
            f"/platform/tenants/{self.tenant_id}/stores/{store_id}",
        )
        department_detail = await self.platform.get(
            f"/platform/tenants/{self.tenant_id}/departments/{department.json()['id']}",
        )
        self.assertEqual(store_detail.status_code, 200, store_detail.text)
        self.assertEqual(department_detail.status_code, 200, department_detail.text)
        self.assertEqual(store_detail.json()["effectiveStatus"], "disabled")
        self.assertEqual(department_detail.json()["effectiveStatus"], "disabled")
        restored = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/organizations/{self.initial_org_id}/status",
            json={"version": disabled.json()["version"], "status": "active", "reason": "恢复组织"},
        )
        self.assertEqual(restored.status_code, 200)
        audit = self.one(
            "SELECT actor_type, actor_member_id, outcome FROM audit_events "
            "WHERE tenant_id = %s AND action = 'tenant.organization.manage' AND target_id = %s "
            "AND reason = '组织停用' ORDER BY id DESC LIMIT 1",
            (self.tenant_id, self.initial_org_id),
        )
        self.assertEqual((audit["actor_type"], audit["outcome"]), ("tenant", "success"))
        self.assertIsNotNone(audit["actor_member_id"])

    async def test_member_version_last_admin_and_scope_expansion(self) -> None:
        members = await self.tenant.get("/tenant/members")
        self.assertEqual(members.status_code, 200, members.text)
        admin = next(item for item in members.json()["items"] if item["id"] == self.initial_member_id)
        last_admin = await self.tenant.post(f"/tenant/members/{self.initial_member_id}/status", json={
            "version": admin["version"], "status": "disabled", "reason": "停用唯一管理员",
        })
        self.assertEqual((last_admin.status_code, last_admin.json()["code"]), (409, "LAST_ADMIN_PROTECTED"))
        stale = await self.tenant.patch(f"/tenant/members/{self.initial_member_id}", json={
            "version": 99, "displayName": "冲突管理员", "contact": "13800000000",
        })
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "VERSION_CONFLICT"))

        limited_role = "limited-" + secrets.token_hex(4)
        role_id = str(uuid4())
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO tenant_roles (id, tenant_id, code, name, description, version, status, created_at) "
                "VALUES (%s, %s, %s, '受限成员', '仅可创建成员', 1, 'active', UTC_TIMESTAMP(6))",
                (role_id, self.tenant_id, limited_role),
            )
            cursor.execute(
                "INSERT INTO tenant_role_actions (tenant_id, role_id, action_id) "
                "SELECT %s, %s, permission.id FROM permission_actions AS permission "
                "WHERE permission.code IN ('tenant.member.read', 'tenant.member.create')",
                (self.tenant_id, role_id),
            )
        limited_username = "limited-" + secrets.token_hex(5)
        created = await self.tenant.post("/tenant/members", json={
            "username": limited_username, "displayName": "受限成员", "contact": "13600000000",
            "roleId": role_id, "organizationId": self.initial_org_id,
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(created.status_code, 201, created.text)
        limited_token = self.invitation_token(created.json()["invitation"]["id"])
        limited_client = await self.client()
        activation = await limited_client.post("/tenant/auth/invitations/activate", json={
            "token": limited_token, "password": self.password,
        })
        self.assertEqual(activation.status_code, 200, activation.text)
        expansion = await limited_client.post("/tenant/members", json={
            "username": "escalate-" + secrets.token_hex(4), "displayName": "越权", "contact": "13500000000",
            "roleId": self.role_id, "organizationId": self.initial_org_id,
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual((expansion.status_code, expansion.json()["code"]), (403, "SCOPE_EXPANSION_DENIED"))

        limited_member_id = created.json()["member"]["id"]
        limited_detail = await self.tenant.get(f"/tenant/members/{limited_member_id}")
        scope_stale = await self.tenant.put(f"/tenant/members/{limited_member_id}/scope", json={
            "version": 99, "roleId": role_id, "organizationId": self.initial_org_id,
        })
        self.assertEqual((scope_stale.status_code, scope_stale.json()["code"]), (409, "VERSION_CONFLICT"))
        scope_replaced = await self.tenant.put(f"/tenant/members/{limited_member_id}/scope", json={
            "version": limited_detail.json()["version"], "roleId": role_id,
            "organizationId": self.initial_org_id,
        })
        self.assertEqual(scope_replaced.status_code, 200, scope_replaced.text)
        second_admin = await self.tenant.post("/tenant/members", json={
            "username": "admin2-" + secrets.token_hex(4), "displayName": "第二管理员",
            "contact": "13400000000", "roleId": self.role_id, "organizationId": self.initial_org_id,
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(second_admin.status_code, 201, second_admin.text)
        second_token = self.invitation_token(second_admin.json()["invitation"]["id"])
        second_client = await self.client()
        self.assertEqual((await second_client.post("/tenant/auth/invitations/activate", json={
            "token": second_token, "password": self.password,
        })).status_code, 200)
        current = await self.tenant.get(f"/tenant/members/{self.initial_member_id}")
        disabled = await self.tenant.post(f"/tenant/members/{self.initial_member_id}/status", json={
            "version": current.json()["version"], "status": "disabled", "reason": "管理员交接",
        })
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertEqual((await self.tenant.get("/tenant/auth/me")).status_code, 401)
        failure_audit = self.one(
            "SELECT actor_member_id, outcome, reason, request_id FROM audit_events "
            "WHERE tenant_id = %s AND action = 'tenant.member.status' AND outcome = 'rejected' "
            "ORDER BY id DESC LIMIT 1",
            (self.tenant_id,),
        )
        self.assertIsNotNone(failure_audit["actor_member_id"])
        self.assertEqual(failure_audit["reason"], "LAST_ADMIN_PROTECTED")
        self.assertIsNotNone(failure_audit["request_id"])

    async def test_narrow_store_and_department_scope_management(self) -> None:
        async def create_scoped_client(label: str, store_id: str | None, department_id: str | None):
            scope_type = "department" if department_id else ("store" if store_id else "organization")
            response = await self.tenant.post("/tenant/members", json={
                "username": label + "-" + secrets.token_hex(4), "displayName": label,
                "contact": "13200000000", "roleId": self.role_id, "scopeType": scope_type,
                "organizationId": self.initial_org_id, "storeId": store_id,
                "departmentId": department_id,
            }, headers={"Idempotency-Key": str(uuid4())})
            self.assertEqual(response.status_code, 201, response.text)
            invitation_id = response.json()["invitation"]["id"]
            token = self.invitation_token(invitation_id)
            client = await self.client()
            activation = await client.post("/tenant/auth/invitations/activate", json={
                "token": token, "password": self.password,
            })
            self.assertEqual(activation.status_code, 200, activation.text)
            return client, response.json()["member"]["id"]

        store_client, store_member_id = await create_scoped_client(
            "store-scope", self.initial_store_id, None,
        )
        org_version = self.one(
            "SELECT version FROM tenant_organizations WHERE id = %s", (self.initial_org_id,),
        )["version"]
        self.assertEqual((await store_client.post("/tenant/organizations", json={
            "code": "DENIED-ORG", "name": "Denied",
        })).status_code, 404)
        self.assertEqual((await store_client.patch(f"/tenant/organizations/{self.initial_org_id}", json={
            "version": org_version, "code": "ORG-DENIED", "name": "Denied",
        })).status_code, 404)
        self.assertEqual((await store_client.post(f"/tenant/organizations/{self.initial_org_id}/status", json={
            "version": org_version, "status": "disabled", "reason": "denied",
        })).status_code, 404)
        self.assertEqual((await store_client.post("/tenant/stores", json={
            "organizationId": self.initial_org_id, "code": "DENIED-STORE", "name": "Denied",
            "address": "Denied", "confirmedBy": "Denied",
        })).status_code, 404)
        org_grant = await store_client.post("/tenant/members", json={
            "username": "denied-grant-" + secrets.token_hex(4), "displayName": "Denied",
            "contact": "13100000000", "roleId": self.role_id,
            "organizationId": self.initial_org_id,
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual((org_grant.status_code, org_grant.json()["code"]), (403, "SCOPE_EXPANSION_DENIED"))
        store_member = await store_client.get(f"/tenant/members/{store_member_id}")
        self.assertEqual(store_member.status_code, 200, store_member.text)
        tenant_scope_expansion = await store_client.put(
            f"/tenant/members/{store_member_id}/scope", json={
                "version": store_member.json()["version"], "roleId": self.role_id,
                "scopeType": "tenant",
            },
        )
        self.assertEqual(
            (tenant_scope_expansion.status_code, tenant_scope_expansion.json()["code"]),
            (403, "SCOPE_EXPANSION_DENIED"),
        )

        department_client, _ = await create_scoped_client(
            "department-scope", self.initial_store_id, self.initial_department_id,
        )
        self.assertEqual((await department_client.post("/tenant/organizations", json={
            "code": "DEPT-DENIED-ORG", "name": "Denied",
        })).status_code, 404)
        store_version = self.one(
            "SELECT version FROM tenant_stores WHERE id = %s", (self.initial_store_id,),
        )["version"]
        self.assertEqual((await department_client.patch(f"/tenant/stores/{self.initial_store_id}", json={
            "version": store_version, "organizationId": self.initial_org_id,
            "code": "DENIED-STORE", "name": "Denied", "address": "Denied", "confirmedBy": "Denied",
        })).status_code, 404)
        self.assertEqual((await department_client.post("/tenant/departments", json={
            "organizationId": self.initial_org_id, "storeId": self.initial_store_id,
            "code": "DENIED-DEPT", "name": "Denied", "scope": "store",
        })).status_code, 404)

        second_store = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/stores", json={
                "organizationId": self.initial_org_id, "code": "SECOND-STORE",
                "name": "Second Store", "address": "Second", "confirmedBy": "Tester",
            },
        )
        self.assertEqual(second_store.status_code, 201, second_store.text)
        department = self.one(
            "SELECT code, name, version FROM tenant_departments WHERE id = %s",
            (self.initial_department_id,),
        )
        mismatch = await self.platform.patch(
            f"/platform/tenants/{self.tenant_id}/departments/{self.initial_department_id}",
            json={
                "version": department["version"], "organizationId": self.initial_org_id,
                "storeId": second_store.json()["id"], "code": department["code"],
                "name": department["name"], "scope": "store",
            },
        )
        self.assertEqual(mismatch.status_code, 404)

    async def test_last_admin_locking_invited_and_concurrent_stop(self) -> None:
        invited = await self.tenant.post("/tenant/members", json={
            "username": "invited-admin-" + secrets.token_hex(4), "displayName": "Invited Admin",
            "contact": "13000000000", "roleId": self.role_id,
            "organizationId": self.initial_org_id,
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(invited.status_code, 201, invited.text)
        invited_id = invited.json()["member"]["id"]
        invited_detail = await self.tenant.get(f"/tenant/members/{invited_id}")
        activated_by_status = await self.tenant.post(f"/tenant/members/{invited_id}/status", json={
            "version": invited_detail.json()["version"], "status": "active", "reason": "bypass",
        })
        self.assertEqual(
            (activated_by_status.status_code, activated_by_status.json()["code"]),
            (409, "INVITATION_REQUIRED"),
        )
        initial = await self.tenant.get(f"/tenant/members/{self.initial_member_id}")
        protected = await self.tenant.post(f"/tenant/members/{self.initial_member_id}/status", json={
            "version": initial.json()["version"], "status": "disabled", "reason": "handover",
        })
        self.assertEqual((protected.status_code, protected.json()["code"]), (409, "LAST_ADMIN_PROTECTED"))
        narrowed = await self.tenant.put(f"/tenant/members/{self.initial_member_id}/scope", json={
            "version": initial.json()["version"], "roleId": self.role_id, "scopeType": "store",
            "organizationId": self.initial_org_id, "storeId": self.initial_store_id,
        })
        self.assertEqual(narrowed.status_code, 409, narrowed.text)
        self.assertEqual(narrowed.json()["code"], "LAST_ADMIN_PROTECTED")
        shortened = await self.tenant.put(f"/tenant/members/{self.initial_member_id}/scope", json={
            "version": initial.json()["version"], "roleId": self.role_id,
            "organizationId": self.initial_org_id, "validUntil": "2027-12-31",
        })
        self.assertEqual(shortened.status_code, 409, shortened.text)
        self.assertEqual(shortened.json()["code"], "LAST_ADMIN_PROTECTED")

        second = await self.tenant.post("/tenant/members", json={
            "username": "second-admin-" + secrets.token_hex(4), "displayName": "Second Admin",
            "contact": "12900000000", "roleId": self.role_id,
            "organizationId": self.initial_org_id,
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(second.status_code, 201, second.text)
        second_id = second.json()["member"]["id"]
        second_invitation = second.json()["invitation"]["id"]
        second_token = self.invitation_token(second_invitation)
        second_client = await self.client()
        self.assertEqual((await second_client.post("/tenant/auth/invitations/activate", json={
            "token": second_token, "password": self.password,
        })).status_code, 200)
        current_initial = await self.tenant.get(f"/tenant/members/{self.initial_member_id}")
        current_second = await self.tenant.get(f"/tenant/members/{second_id}")
        responses = await asyncio.gather(
            self.tenant.post(f"/tenant/members/{second_id}/status", json={
                "version": current_second.json()["version"], "status": "disabled", "reason": "mutual-a",
            }),
            second_client.post(f"/tenant/members/{self.initial_member_id}/status", json={
                "version": current_initial.json()["version"], "status": "disabled", "reason": "mutual-b",
            }),
        )
        self.assertEqual(sum(response.status_code == 200 for response in responses), 1)
        rejected = next(response for response in responses if response.status_code != 200)
        self.assertIn(rejected.status_code, {401, 404, 409}, rejected.text)
        if rejected.status_code == 409:
            self.assertEqual(rejected.json()["code"], "LAST_ADMIN_PROTECTED")
        active_admins = self.one(
            "SELECT COUNT(DISTINCT member.id) AS total FROM tenant_members AS member "
            "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
            "AND grant_row.member_id = member.id AND grant_row.status = 'active' "
            "JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
            "WHERE member.tenant_id = %s AND member.status = 'active' AND role.code = 'tenant_admin' "
            "AND grant_row.valid_until > UTC_TIMESTAMP(6)",
            (self.tenant_id,),
        )["total"]
        self.assertEqual(active_admins, 1)

    async def test_platform_overview_aggregates_more_than_one_thousand_tenants(self) -> None:
        assign_platform_role(self.database, self.platform_username, "platform_admin")
        now = self.one("SELECT UTC_TIMESTAMP(6) AS now")["now"]
        rows = []
        for index in range(1005):
            suffix = f"bulk-{index}-{secrets.token_hex(2)}"
            rows.append((
                str(uuid4()), suffix.upper(), suffix.upper(), suffix, suffix,
                "SUBJECT-" + suffix, "SUBJECT-" + suffix.upper(), "Tester", "13800000000",
                "2026-01-01", "2030-12-31", self.platform_account_id, now, now,
            ))
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO tenants "
                "(id, code, normalized_code, name, legal_name, subject_identifier, "
                "normalized_subject_identifier, contact_name, contact_phone, valid_from, valid_until, "
                "status, version, created_by, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', 1, %s, %s, %s)",
                rows,
            )
        overview = await self.platform.get("/platform/overview")
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertGreater(overview.json()["tenants"], 1000)

    async def test_workspace_and_overview_scope(self) -> None:
        workspace = await self.tenant.get("/tenant/workspace")
        self.assertEqual(workspace.status_code, 200, workspace.text)
        self.assertTrue(workspace.json()["permissions"]["canManageOrganizations"])
        self.assertTrue(workspace.json()["visibleScopes"])
        overview = await self.tenant.get("/tenant/overview")
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertGreaterEqual(overview.json()["organizations"], 1)
        platform_overview = await self.platform.get("/platform/overview")
        self.assertEqual(platform_overview.status_code, 200, platform_overview.text)
        self.assertGreaterEqual(platform_overview.json()["tenants"], 1)
        platform_workspace = await self.platform.get(f"/platform/tenants/{self.tenant_id}/workspace")
        self.assertEqual(platform_workspace.status_code, 200, platform_workspace.text)
        self.assertEqual(platform_workspace.json()["tenant"]["id"], self.tenant_id)

    async def test_invitation_outbox_failure_retry_and_idempotent_state(self) -> None:
        username = "outbox-" + secrets.token_hex(4)
        payload = {
            "username": username, "displayName": "Outbox Member", "contact": "12800000000",
            "roleId": self.role_id, "organizationId": self.initial_org_id,
        }
        key = str(uuid4())
        member_service = self.app.state.member_service
        with patch.object(member_service._outbox._delivery, "deliver", side_effect=RuntimeError("provider down")):
            first = await self.tenant.post(
                "/tenant/members", json=payload, headers={"Idempotency-Key": key},
            )
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json()["invitation"]["status"], "pending_delivery")
        invitation_id = first.json()["invitation"]["id"]
        self.assertEqual(list(self.delivery_dir.glob("*.json")), [])
        replay_failed = await self.tenant.post(
            "/tenant/members", json=payload, headers={"Idempotency-Key": key},
        )
        self.assertEqual(replay_failed.status_code, 200, replay_failed.text)
        self.assertEqual(replay_failed.json()["invitation"]["status"], "pending_delivery")
        outbox = self.one(
            "SELECT status, attempts, encrypted_token FROM tenant_invitation_outbox "
            "WHERE invitation_id = %s", (invitation_id,),
        )
        self.assertEqual(outbox["status"], "pending")
        self.assertGreaterEqual(outbox["attempts"], 1)
        self.assertTrue(outbox["encrypted_token"])
        recovered_token = self.invitation_token(invitation_id)
        self.assertNotIn(recovered_token.encode(), outbox["encrypted_token"])
        with self.assertRaises(AccessError) as not_due:
            retry_invitation_outbox(self.database, self.app.state.settings, invitation_id)
        self.assertEqual(not_due.exception.code, "INVITATION_RETRY_NOT_DUE")

        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_invitation_outbox SET next_attempt_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND, "
                "status = 'processing', lease_until = UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE, "
                "lease_token = UUID() WHERE invitation_id = %s",
                (invitation_id,),
            )
        with self.assertRaises(AccessError) as in_progress:
            retry_invitation_outbox(self.database, self.app.state.settings, invitation_id)
        self.assertEqual(in_progress.exception.code, "INVITATION_RETRY_IN_PROGRESS")

        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_invitation_outbox SET lease_until = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND "
                "WHERE invitation_id = %s",
                (invitation_id,),
            )
        calls = []
        call_lock = threading.Lock()

        def slow_delivery(*args, **kwargs):
            with call_lock:
                calls.append(1)
            time.sleep(0.2)
            return datetime.now(UTC).replace(tzinfo=None)

        outbox_service = self.app.state.member_service._outbox
        with patch.object(outbox_service._delivery, "deliver", side_effect=slow_delivery):
            delivered_results = await asyncio.gather(
                asyncio.to_thread(
                    outbox_service.attempt, self.tenant_id, invitation_id, str(uuid4()), actor_member_id=self.initial_member_id,
                ),
                asyncio.to_thread(
                    outbox_service.attempt, self.tenant_id, invitation_id, str(uuid4()), actor_member_id=self.initial_member_id,
                ),
            )
        self.assertEqual(sum(result is not None for result in delivered_results), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(list(self.delivery_dir.glob("*.json")), [])
        replay_delivered = await self.tenant.post(
            "/tenant/members", json=payload, headers={"Idempotency-Key": key},
        )
        self.assertEqual(replay_delivered.status_code, 200, replay_delivered.text)
        self.assertEqual(replay_delivered.json()["invitation"]["status"], "pending")
        self.assertIsNotNone(replay_delivered.json()["invitation"]["deliveredAt"])
        self.assertNotIn("token", replay_delivered.text.lower())
        self.assertEqual(self.one(
            "SELECT status FROM tenant_invitation_outbox WHERE invitation_id = %s", (invitation_id,),
        )["status"], "delivered")

    async def test_invitation_expired_and_revoked(self) -> None:
        async def create_invited(label: str) -> tuple[str, str]:
            username = label + "-" + secrets.token_hex(4)
            response = await self.tenant.post("/tenant/members", json={
                "username": username, "displayName": label, "contact": "13300000000",
                "roleId": self.role_id, "organizationId": self.initial_org_id,
            }, headers={"Idempotency-Key": str(uuid4())})
            self.assertEqual(response.status_code, 201, response.text)
            invitation_id = response.json()["invitation"]["id"]
            return invitation_id, self.invitation_token(invitation_id)

        expired_id, expired_token = await create_invited("expired")
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_invitations SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND "
                "WHERE id = %s", (expired_id,),
            )
        expired = await self.tenant.post(
            "/tenant/auth/invitations/verify", json={"token": expired_token},
        )
        self.assertEqual((expired.status_code, expired.json()["code"]), (410, "INVITATION_EXPIRED"))

        revoked_id, revoked_token = await create_invited("revoked")
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_invitations SET status = 'revoked', revoked_at = UTC_TIMESTAMP(6) "
                "WHERE id = %s", (revoked_id,),
            )
        revoked = await self.tenant.post(
            "/tenant/auth/invitations/verify", json={"token": revoked_token},
        )
        self.assertEqual((revoked.status_code, revoked.json()["code"]), (410, "INVITATION_REVOKED"))
    async def test_two_tenant_isolation(self) -> None:
        second_result, _ = await self.create_tenant("second")
        second_org = self.one(
            "SELECT id FROM tenant_organizations WHERE tenant_id = %s ORDER BY created_at LIMIT 1",
            (second_result["tenantId"],),
        )["id"]
        self.assertEqual((await self.tenant.get(f"/tenant/organizations/{second_org}")).status_code, 404)
        self.assertEqual((await self.tenant.get(
            f"/platform/tenants/{second_result['tenantId']}/workspace",
        )).status_code, 401)

    async def test_old_005_initial_admin_upgrade_and_tenant_scope_cli(self) -> None:
        role_id = self.role_id
        username = self.one(
            "SELECT username FROM tenant_members WHERE id = %s", (self.initial_member_id,),
        )["username"]
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_member_grants SET scope_type = 'organization', "
                "scope_organization_id = %s, scope_store_id = NULL, scope_department_id = NULL "
                "WHERE tenant_id = %s AND member_id = %s AND role_id = %s AND status = 'active'",
                (self.initial_org_id, self.tenant_id, self.initial_member_id, role_id),
            )
            cursor.execute(
                "UPDATE tenant_members SET is_initial_admin = FALSE WHERE id = %s",
                (self.initial_member_id,),
            )
        migration_sql = Path(
            'app/database/migrations/007_initial_admin_scope_upgrade.sql',
        ).read_text(encoding='utf-8')
        for _ in range(2):
            with self.database.transaction() as connection, connection.cursor() as cursor:
                for statement in migration_sql.split(';'):
                    if statement.strip():
                        cursor.execute(statement)

        initial = self.one(
            "SELECT is_initial_admin FROM tenant_members WHERE id = %s", (self.initial_member_id,),
        )
        self.assertTrue(initial["is_initial_admin"])
        tenant_grants = self.all(
            "SELECT scope_type, status FROM tenant_member_grants "
            "WHERE tenant_id = %s AND member_id = %s AND role_id = %s AND scope_type = 'tenant'",
            (self.tenant_id, self.initial_member_id, role_id),
        )
        self.assertEqual(tenant_grants, [{"scope_type": "tenant", "status": "active"}])
        historical = self.all(
            "SELECT scope_type, status FROM tenant_member_grants "
            "WHERE tenant_id = %s AND member_id = %s AND role_id = %s AND scope_type = 'organization'",
            (self.tenant_id, self.initial_member_id, role_id),
        )
        self.assertEqual(historical, [{"scope_type": "organization", "status": "active"}])

        created = await self.tenant.post("/tenant/organizations", json={
            "code": "UPGRADED-ORG", "name": "Upgraded Org",
        })
        self.assertEqual(created.status_code, 201, created.text)

        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM tenant_member_grants WHERE tenant_id = %s AND member_id = %s "
                "AND role_id = %s AND scope_type = 'tenant'",
                (self.tenant_id, self.initial_member_id, role_id),
            )
        first = assign_tenant_admin_scope(self.database, self.tenant_code, username)
        second = assign_tenant_admin_scope(self.database, self.tenant_code, username)
        self.assertTrue(first["tenantScopeAdded"])
        self.assertFalse(second["tenantScopeAdded"])

    async def test_platform_can_explicitly_grant_tenant_scope(self) -> None:
        assign_platform_role(self.database, self.platform_username, "platform_admin")
        username = "tenant-scope-" + secrets.token_hex(4)
        response = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/members",
            json={
                "username": username, "displayName": "Tenant Scope Admin", "contact": "12700000000",
                "roleId": self.role_id, "scopeType": "tenant",
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(response.status_code, 201, response.text)
        scopes = response.json()["member"]["scopes"]
        self.assertEqual(scopes[0]["scopeType"], "tenant")
        self.assertIsNone(scopes[0]["organizationId"])
        self.assertNotIn("token", response.text.lower())

    async def test_old_007_database_upgrades_to_008_idempotently(self) -> None:
        outbox_id = str(uuid4())
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS total FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox' "
                "AND CONSTRAINT_NAME = 'ck_tenant_invitation_outbox_lease_token'",
            )
            if cursor.fetchone()["total"]:
                cursor.execute(
                    "ALTER TABLE tenant_invitation_outbox DROP CHECK ck_tenant_invitation_outbox_lease_token",
                )
            cursor.execute(
                "SELECT COUNT(*) AS total FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox' "
                "AND INDEX_NAME = 'ix_tenant_invitation_outbox_lease'",
            )
            if cursor.fetchone()["total"]:
                cursor.execute(
                    "ALTER TABLE tenant_invitation_outbox DROP INDEX ix_tenant_invitation_outbox_lease",
                )
            cursor.execute(
                "SELECT COUNT(*) AS total FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox' "
                "AND COLUMN_NAME = 'lease_token'",
            )
            if cursor.fetchone()["total"]:
                cursor.execute("ALTER TABLE tenant_invitation_outbox DROP COLUMN lease_token")
            cursor.execute(
                "INSERT INTO tenant_invitation_outbox "
                "(id, tenant_id, invitation_id, provider, encrypted_token, status, attempts, "
                "next_attempt_at, lease_until, created_at, updated_at) "
                "VALUES (%s, %s, %s, 'controlled', %s, 'processing', 1, "
                "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6)) "
                "ON DUPLICATE KEY UPDATE status = 'processing', lease_until = UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE",
                (outbox_id, self.tenant_id, self.initial_invitation_id, b"encrypted"),
            )

        migration_sql = Path('app/database/migrations/008_outbox_lease_token.sql').read_text(
            encoding='utf-8',
        )
        for _ in range(2):
            with self.database.transaction() as connection, connection.cursor() as cursor:
                for statement in migration_sql.split(';'):
                    if statement.strip():
                        cursor.execute(statement)

        versions = self.all("SELECT version FROM schema_migrations ORDER BY version")
        self.assertEqual(
            [row["version"] for row in versions],
            ["001", "002", "003", "004", "005", "006", "007", "008", "009", "010", "011", "012", "013", "014", "015"],
        )
        columns = {row["COLUMN_NAME"] for row in self.all(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'",
        )}
        self.assertIn("lease_token", columns)
        indexes = {row["INDEX_NAME"] for row in self.all(
            "SELECT INDEX_NAME FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'",
        )}
        self.assertIn("ix_tenant_invitation_outbox_lease", indexes)
        outbox = self.one(
            "SELECT status, lease_until, lease_token FROM tenant_invitation_outbox "
            "WHERE invitation_id = %s", (self.initial_invitation_id,),
        )
        self.assertEqual((outbox["status"], outbox["lease_until"], outbox["lease_token"]), ("pending", None, None))

    def test_migration_added_b3_schema(self) -> None:
        columns = {row["COLUMN_NAME"] for row in self.all(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_members'",
        )}
        self.assertIn("password_hash", columns)
        self.assertIn("version", columns)
        self.assertIn("is_initial_admin", columns)
        invitation_columns = {row["COLUMN_NAME"] for row in self.all(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitations'",
        )}
        self.assertTrue({"used_at", "revoked_at", "delivered_at", "delivery_provider"} <= invitation_columns)
        self.assertIsNotNone(self.one(
            "SELECT id FROM permission_actions WHERE code = 'tenant.organization.manage'",
        ))
        self.assertIsNotNone(self.one(
            "SELECT id FROM permission_actions WHERE code = 'tenant.organization.create'",
        ))
        outbox_columns = {row["COLUMN_NAME"] for row in self.all(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'",
        )}
        self.assertIn("encrypted_token", outbox_columns)
        self.assertIn("lease_until", outbox_columns)
        self.assertIn("lease_token", outbox_columns)
