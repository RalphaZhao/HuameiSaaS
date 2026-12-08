import asyncio
import secrets
from uuid import uuid4

from app.cli import assign_platform_role, create_platform_account
from tests.governance_support import GovernanceMySQLBase


class GovernanceAccountMySQLTests(GovernanceMySQLBase):
    async def test_account_crud_idempotency_version_and_auth_epoch(self) -> None:
        roles = {
            row["code"]: row["id"] for row in self.all(
                "SELECT id, code FROM platform_roles WHERE code IN ('platform_admin', 'platform_operator')",
            )
        }
        key = str(uuid4())
        username = "governance-account-" + secrets.token_hex(5)
        initial_password = "Created!Pass" + secrets.token_hex(4)
        created = await self.platform.post("/platform/accounts", json={
            "username": username, "displayName": "治理账号", "contact": "governance@example.test",
            "initialPassword": initial_password, "roleIds": [roles["platform_operator"]],
        }, headers={"Idempotency-Key": key})
        self.assertEqual(created.status_code, 201, created.text)
        account = created.json()
        self.assertEqual(account["authEpoch"], 1)
        self.assertNotIn(initial_password, created.text)
        replay = await self.platform.post("/platform/accounts", json={
            "username": username, "displayName": "治理账号", "contact": "governance@example.test",
            "initialPassword": initial_password, "roleIds": [roles["platform_operator"]],
        }, headers={"Idempotency-Key": key})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["id"], account["id"])
        self.assertNotIn(initial_password, replay.text)
        created_client = await self.client()
        login = await created_client.post("/auth/platform/login", json={
            "username": username, "password": initial_password,
        })
        self.assertEqual(login.status_code, 200, login.text)
        conflict = await self.platform.post("/platform/accounts", json={
            "username": "governance-other", "displayName": "冲突账号",
            "contact": "conflict@example.test", "initialPassword": initial_password, "roleIds": [],
        }, headers={"Idempotency-Key": key})
        self.assertEqual((conflict.status_code, conflict.json()["code"]), (409, "IDEMPOTENCY_CONFLICT"))

        updated = await self.platform.patch(f'/platform/accounts/{account["id"]}', json={
            "version": 1, "displayName": "治理账号二", "contact": "new@example.test",
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["version"], 2)
        stale = await self.platform.patch(f'/platform/accounts/{account["id"]}', json={
            "version": 1, "displayName": "旧版本", "contact": "old@example.test",
        })
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "VERSION_CONFLICT"))
        audit_payload = self.one(
            "SELECT CONCAT(COALESCE(before_data, ''), COALESCE(after_data, '')) AS payload "
            "FROM audit_events WHERE action = 'platform.account.create' AND target_id = %s",
            (account["id"],),
        )["payload"]
        self.assertNotIn(initial_password, audit_payload)

        victim_name = "epoch-" + secrets.token_hex(5)
        create_platform_account(self.database, victim_name, "代次账号", self.password)
        assign_platform_role(self.database, victim_name, "platform_operator")
        victim = await self.client()
        self.assertEqual((await victim.post("/auth/platform/login", json={
            "username": victim_name, "password": self.password,
        })).status_code, 200)
        victim_id = self.one("SELECT id FROM platform_accounts WHERE username = %s", (victim_name,))["id"]
        victim_view = (await self.platform.get(f"/platform/accounts/{victim_id}")).json()
        bound = await self.platform.put(f"/platform/accounts/{victim_id}/role-bindings", json={
            "version": victim_view["version"], "reason": "提升平台管理员",
            "bindings": [{"roleId": roles["platform_admin"], "scopeType": "tenant",
                          "organizationId": None, "storeId": None, "departmentId": None}],
        })
        self.assertEqual(bound.status_code, 200, bound.text)
        stale_epoch = await victim.get("/auth/me")
        self.assertEqual(
            (stale_epoch.status_code, stale_epoch.json()["code"]), (401, "AUTH_EPOCH_STALE"),
        )
        self.assertEqual(
            self.one("SELECT COUNT(*) AS total FROM audit_events WHERE action = 'platform.account.roles' "
                     "AND target_id = %s AND outcome = 'success'", (victim_id,))["total"], 1,
        )

    async def test_last_platform_admin_and_concurrent_disable(self) -> None:
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE platform_accounts SET status = 'disabled' WHERE id <> %s",
                (self.platform_account_id,),
            )
        self_disable = await self.platform.post(f"/platform/accounts/{self.platform_account_id}/status", json={
            "version": 1, "status": "disabled", "reason": "最后管理员自停用",
        })
        self.assertEqual(
            (self_disable.status_code, self_disable.json()["code"]),
            (409, "LAST_PLATFORM_ADMIN_PROTECTED"),
        )
        second_name = "admin-b-" + secrets.token_hex(5)
        create_platform_account(self.database, second_name, "并发管理员", self.password)
        assign_platform_role(self.database, second_name, "platform_admin")
        second = await self.client()
        self.assertEqual((await second.post("/auth/platform/login", json={
            "username": second_name, "password": self.password,
        })).status_code, 200)
        second_id = self.one("SELECT id FROM platform_accounts WHERE username = %s", (second_name,))["id"]
        first_version = (await self.platform.get(
            f"/platform/accounts/{self.platform_account_id}",
        )).json()["version"]
        second_version = (await second.get(f"/platform/accounts/{second_id}")).json()["version"]

        async def disable(client, target_id: str, version: int):
            return await client.post(f"/platform/accounts/{target_id}/status", json={
                "version": version, "status": "disabled", "reason": "并发停用",
            })

        first_response, second_response = await asyncio.gather(
            disable(self.platform, second_id, second_version),
            disable(second, self.platform_account_id, first_version),
        )
        statuses = (first_response.status_code, second_response.status_code)
        self.assertEqual(statuses.count(200), 1, f"first={first_response.text} second={second_response.text}")
        self.assertIn(401 if statuses[0] == 200 else statuses[0], {401, 409})
        self.assertEqual(self.one(
            "SELECT COUNT(DISTINCT account.id) AS total FROM platform_accounts AS account "
            "JOIN platform_account_role_bindings AS binding ON binding.account_id = account.id "
            "JOIN platform_roles AS role ON role.id = binding.role_id "
            "WHERE account.status = 'active' AND binding.status = 'active' "
            "AND role.code = 'platform_admin'",
        )["total"], 1)

    async def test_account_validation_and_scope_filtered_list(self) -> None:
        missing_contact = await self.platform.post("/platform/accounts", json={
            "username": "missing-contact", "displayName": "缺联系方式",
            "initialPassword": "Valid!Pass123", "roleIds": [],
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual((missing_contact.status_code, missing_contact.json()["code"]), (422, "VALIDATION_ERROR"))
        weak_password = await self.platform.post("/platform/accounts", json={
            "username": "weak-password", "displayName": "弱密码", "contact": "weak@example.test",
            "initialPassword": "onlylowercase", "roleIds": [],
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual((weak_password.status_code, weak_password.json()["code"]), (422, "PASSWORD_POLICY"))
        tenants = await self.platform.get("/platform/accounts?page=1&pageSize=100")
        self.assertEqual(tenants.status_code, 200, tenants.text)
        self.assertGreaterEqual(tenants.json()["total"], 1)
        self.assertIn("permissions", tenants.json())
        self.assertTrue(tenants.json()["permissions"]["canCreate"])
        actions = await self.platform.get("/access/actions?surface=platform")
        self.assertEqual(actions.status_code, 200, actions.text)
        self.assertTrue(any(item["code"] == "platform.account.manage" for item in actions.json()["items"]))
        no_store = await self.platform.get("/platform/accounts")
        self.assertEqual(no_store.headers["Cache-Control"], "no-store")
        self.assertIn("X-Request-ID", no_store.headers)