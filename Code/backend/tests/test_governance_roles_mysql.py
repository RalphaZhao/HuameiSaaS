import asyncio
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.cli import assign_platform_role, create_platform_account
from tests.governance_support import GovernanceMySQLBase


class GovernanceRoleGrantMySQLTests(GovernanceMySQLBase):
    async def test_role_preview_versions_members_and_auth_epoch(self) -> None:
        self.assertEqual(self.one(
            "SELECT COUNT(*) AS total FROM role_versions WHERE role_type = 'tenant' AND role_id = %s",
            (self.role_id,),
        )["total"], 1)
        operator_name = "role-op-" + secrets.token_hex(5)
        create_platform_account(self.database, operator_name, "角色操作员", self.password)
        assign_platform_role(self.database, operator_name, "platform_operator")
        operator = await self.client()
        self.assertEqual((await operator.post("/auth/platform/login", json={
            "username": operator_name, "password": self.password,
        })).status_code, 200)
        denied = await operator.post("/platform/roles/new/preview", json={
            "code": "expanded", "name": "越权角色", "description": "",
            "surface": "platform", "tenantId": None,
            "actionCodes": ["access.action.read", "platform.account.manage"], "version": 0,
        })
        self.assertEqual((denied.status_code, denied.json()["code"]), (403, "SCOPE_EXPANSION_DENIED"))

        body = {
            "code": "custom-audit-" + secrets.token_hex(4), "name": "自定义审计",
            "description": "B4 角色", "surface": "platform", "tenantId": None,
            "actionCodes": ["access.action.read", "access.role.read"], "version": 0,
        }
        preview = await self.platform.post("/platform/roles/new/preview", json=body)
        self.assertEqual(preview.status_code, 200, preview.text)
        token = preview.json()["previewToken"]
        created = await self.platform.post("/platform/roles", json={**body, "previewToken": token})
        self.assertEqual(created.status_code, 201, created.text)
        role = created.json()
        self.assertEqual(role["version"], 1)
        self.assertFalse(role["builtIn"])
        reused = await self.platform.post("/platform/roles", json={**body, "previewToken": token})
        self.assertEqual((reused.status_code, reused.json()["code"]), (409, "PREVIEW_TOKEN_USED"))

        update_body = {**body, "description": "版本二", "version": 1,
                       "actionCodes": ["access.action.read", "access.effective.check", "access.role.read"]}
        stale_preview = await self.platform.post(f'/platform/roles/{role["id"]}/preview', json=update_body)
        self.assertEqual(stale_preview.status_code, 200, stale_preview.text)
        fresh_preview = await self.platform.post(f'/platform/roles/{role["id"]}/preview', json=update_body)
        self.assertEqual(fresh_preview.status_code, 200, fresh_preview.text)
        updated = await self.platform.patch(f'/platform/roles/{role["id"]}', json={
            **update_body, "previewToken": fresh_preview.json()["previewToken"],
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["version"], 2)
        stale_save = await self.platform.patch(f'/platform/roles/{role["id"]}', json={
            **update_body, "previewToken": stale_preview.json()["previewToken"],
        })
        self.assertEqual((stale_save.status_code, stale_save.json()["code"]), (409, "VERSION_CONFLICT"))
        failure_audit = self.one(
            "SELECT outcome, reason, request_id, actor_account_id, target_id, happened_at "
            "FROM audit_events WHERE request_id = %s", (stale_save.headers["X-Request-ID"],),
        )
        self.assertEqual(failure_audit["outcome"], "rejected")
        self.assertEqual(failure_audit["reason"], "VERSION_CONFLICT")
        self.assertEqual(failure_audit["actor_account_id"], self.platform_account_id)
        self.assertIsNotNone(failure_audit["happened_at"])

        member_name = "role-user-" + secrets.token_hex(5)
        create_platform_account(self.database, member_name, "角色账号", self.password)
        assign_platform_role(self.database, member_name, body["code"])
        role_user = await self.client()
        self.assertEqual((await role_user.post("/auth/platform/login", json={
            "username": member_name, "password": self.password,
        })).status_code, 200)
        third_body = {**update_body, "description": "版本三", "version": 2}
        third_preview = await self.platform.post(f'/platform/roles/{role["id"]}/preview', json=third_body)
        self.assertEqual(third_preview.status_code, 200, third_preview.text)
        third = await self.platform.patch(f'/platform/roles/{role["id"]}', json={
            **third_body, "previewToken": third_preview.json()["previewToken"],
        })
        self.assertEqual(third.status_code, 200, third.text)
        stale = await role_user.get("/auth/me")
        self.assertEqual((stale.status_code, stale.json()["code"]), (401, "AUTH_EPOCH_STALE"))
        versions = await self.platform.get(f'/platform/roles/{role["id"]}/versions')
        self.assertEqual(versions.status_code, 200, versions.text)
        self.assertEqual([item["version"] for item in versions.json()["items"]], [3, 2, 1])
        members = await self.platform.get(f'/platform/roles/{role["id"]}/members')
        self.assertTrue(any(item["username"] == member_name for item in members.json()["items"]))
        self.assertEqual(
            self.one("SELECT COUNT(*) AS total FROM audit_events WHERE action = 'access.role.update' "
                     "AND target_id = %s AND outcome = 'success'", (role["id"],))["total"], 2,
        )
        role_audit = self.one(
            "SELECT role_versions, authorization_snapshot FROM audit_events "
            "WHERE action = 'access.role.update' AND target_id = %s "
            "ORDER BY id DESC LIMIT 1",
            (role["id"],),
        )
        role_versions = role_audit["role_versions"]
        if isinstance(role_versions, str):
            role_versions = json.loads(role_versions)
        authorization = role_audit["authorization_snapshot"]
        if isinstance(authorization, str):
            authorization = json.loads(authorization)
        self.assertIn(3, role_versions)
        self.assertEqual(authorization["roleVersion"], 3)
        self.assertEqual(authorization["roleId"], role["id"])
        self.assertEqual(
            authorization["actionCodes"],
            ["access.action.read", "access.effective.check", "access.role.read"],
        )

    async def test_multi_timed_grants_idempotency_replace_revoke_and_effective(self) -> None:
        url = f"/platform/tenants/{self.tenant_id}/members/{self.tenant_member_id}/grants"
        initial = await self.platform.get(url)
        self.assertEqual(initial.status_code, 200, initial.text)
        self.assertEqual(initial.json()["grantRevision"], 0)
        current_start = datetime.now(UTC) - timedelta(hours=1)
        current_end = current_start + timedelta(days=20)
        future_start = datetime.now(UTC) + timedelta(days=2)
        key = str(uuid4())
        append_body = {
            "grantRevision": 0, "roleId": self.role_id, "scopeType": "organization",
            "organizationId": self.organization_id, "storeId": None, "departmentId": None,
            "startsAt": current_start.isoformat(), "endsAt": current_end.isoformat(), "basis": "首份追加",
        }
        missing_key = await self.platform.post(url, json=append_body)
        self.assertEqual(
            (missing_key.status_code, missing_key.json()["code"]),
            (428, "IDEMPOTENCY_REQUIRED"),
        )
        appended = await self.platform.post(url, json=append_body, headers={"Idempotency-Key": key})
        self.assertEqual(appended.status_code, 200, appended.text)
        self.assertEqual(appended.json()["grantRevision"], 1)
        replay = await self.platform.post(url, json=append_body, headers={"Idempotency-Key": key})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["grantRevision"], 1)
        changed = await self.platform.post(url, json={
            **append_body, "basis": "同键不同正文",
        }, headers={"Idempotency-Key": key})
        self.assertEqual((changed.status_code, changed.json()["code"]), (409, "IDEMPOTENCY_CONFLICT"))
        other_member, _ = await self.create_active_member(
            "idempotency-other-" + secrets.token_hex(4), scope_type="organization",
        )
        other_url = f"/platform/tenants/{self.tenant_id}/members/{other_member}/grants"
        other_bundle = (await self.platform.get(other_url)).json()
        other_resource = await self.platform.post(other_url, json={
            **append_body, "grantRevision": other_bundle["grantRevision"],
        }, headers={"Idempotency-Key": key})
        self.assertEqual(
            (other_resource.status_code, other_resource.json()["code"]),
            (409, "IDEMPOTENCY_CONFLICT"),
        )
        future = {
            "grantRevision": 1, "roleId": self.role_id, "scopeType": "store",
            "organizationId": self.organization_id, "storeId": self.store_id, "departmentId": None,
            "startsAt": future_start.isoformat(),
            "endsAt": (future_start + timedelta(days=10)).isoformat(), "basis": "未来门店授权",
        }
        future_result = await self.platform.post(
            url, json=future, headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(future_result.status_code, 200, future_result.text)
        statuses = {item["basis"]: item["status"] for item in future_result.json()["grants"]}
        self.assertEqual(statuses["首份追加"], "effective")
        self.assertEqual(statuses["未来门店授权"], "pending")

        expired_start = datetime.now(UTC) - timedelta(hours=2)
        expired = await self.platform.post(url, json={
            "grantRevision": 2, "roleId": self.role_id, "scopeType": "department",
            "organizationId": self.organization_id, "storeId": self.store_id,
            "departmentId": self.department_id, "startsAt": expired_start.isoformat(),
            "endsAt": (expired_start + timedelta(days=1)).isoformat(), "basis": "过期历史",
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(expired.status_code, 200, expired.text)
        expired_id = next(item["id"] for item in expired.json()["grants"] if item["basis"] == "过期历史")
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute("UPDATE tenant_member_grants SET valid_until = %s WHERE id = %s", (
                datetime.now(UTC) - timedelta(hours=1), expired_id,
            ))
        expired_list = (await self.platform.get(url)).json()
        self.assertEqual(next(item["status"] for item in expired_list["grants"] if item["id"] == expired_id), "expired")

        replacement = await self.platform.put(url, json={
            "grantRevision": 3, "basis": "整体替换",
            "grants": [
                {"roleId": self.role_id, "scopeType": "tenant", "organizationId": None,
                 "storeId": None, "departmentId": None,
                 "startsAt": current_start.isoformat(), "endsAt": current_end.isoformat(), "basis": "保留管理员"},
                {"roleId": self.role_id, "scopeType": "organization",
                 "organizationId": self.organization_id, "storeId": None, "departmentId": None,
                 "startsAt": future_start.isoformat(),
                 "endsAt": (future_start + timedelta(days=5)).isoformat(), "basis": "计划机构授权"},
            ],
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(replacement.status_code, 200, replacement.text)
        self.assertEqual(replacement.json()["grantRevision"], 4)
        self.assertTrue(any(item["status"] == "revoked" for item in replacement.json()["grants"]))
        planned = next(item for item in replacement.json()["grants"] if item["basis"] == "计划机构授权")
        revoke_key = str(uuid4())
        revoked = await self.platform.post(f'{url}/{planned["id"]}/revoke', json={
            "grantRevision": 4, "reason": "计划取消",
        }, headers={"Idempotency-Key": revoke_key})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(next(item["status"] for item in revoked.json()["grants"]
                             if item["id"] == planned["id"]), "revoked")
        retained_admin = next(
            item for item in revoked.json()["grants"]
            if item["scopeType"] == "tenant" and item["status"] == "effective"
        )
        other_grant_same_key = await self.platform.post(
            f'{url}/{retained_admin["id"]}/revoke', json={
                "grantRevision": revoked.json()["grantRevision"], "reason": "同键不同授权",
            }, headers={"Idempotency-Key": revoke_key},
        )
        self.assertEqual(
            (other_grant_same_key.status_code, other_grant_same_key.json()["code"]),
            (409, "IDEMPOTENCY_CONFLICT"),
        )

        detail = await self.platform.get(f"/platform/tenants/{self.tenant_id}/members/{self.tenant_member_id}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertTrue(detail.json()["scopes"])
        self.assertTrue(detail.json()["scopes"][0]["roleId"])
        self.assertEqual(detail.json()["scopes"][0]["roleName"], "租户管理员")
        self.assertIsInstance(detail.json()["scopes"][0]["roleVersion"], int)
        self.assertIn(detail.json()["scopes"][0]["status"], {"active", "effective"})
        effective = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/effective-permissions/check",
            json={"memberId": self.tenant_member_id, "actionCode": "tenant.member.read", "scopeType": "tenant"},
        )
        self.assertEqual(effective.status_code, 200, effective.text)
        self.assertTrue(effective.json()["allowed"])
        self.assertTrue(effective.json()["roleVersions"])
        self.assertEqual(effective.json()["authEpoch"], self.one(
            "SELECT auth_epoch FROM tenant_members WHERE id = %s", (self.tenant_member_id,),
        )["auth_epoch"])
        self.assertGreaterEqual(self.one(
            "SELECT COUNT(*) AS total FROM audit_events WHERE tenant_id = %s "
            "AND action IN ('tenant.member.grant.append', 'tenant.member.grant.replace', "
            "'tenant.member.grant.revoke') AND outcome = 'success'", (self.tenant_id,),
        )["total"], 3)
        grant_audits = self.all(
            "SELECT role_versions, authorization_snapshot FROM audit_events "
            "WHERE tenant_id = %s AND action IN ('tenant.member.grant.append', "
            "'tenant.member.grant.replace', 'tenant.member.grant.revoke') "
            "AND outcome = 'success' ORDER BY id DESC LIMIT 3",
            (self.tenant_id,),
        )
        for audit_row in grant_audits:
            role_versions = audit_row["role_versions"]
            if isinstance(role_versions, str):
                role_versions = json.loads(role_versions)
            authorization = audit_row["authorization_snapshot"]
            if isinstance(authorization, str):
                authorization = json.loads(authorization)
            self.assertTrue(role_versions)
            self.assertTrue(authorization["grants"])
            self.assertTrue(all("startsAt" in item and "endsAt" in item for item in authorization["grants"]))

    async def test_last_admin_concurrent_scope_chain_and_cross_tenant(self) -> None:
        url = f"/platform/tenants/{self.tenant_id}/members/{self.tenant_member_id}/grants"
        bundle = (await self.platform.get(url)).json()
        current = {"roleId": self.role_id, "scopeType": "tenant", "organizationId": None,
                   "storeId": None, "departmentId": None,
                   "startsAt": self.grant_period()[0], "endsAt": self.grant_period()[1],
                   "basis": "管理员全局授权"}
        denied = await self.platform.put(url, json={
            "grantRevision": bundle["grantRevision"], "basis": "缩窄最后管理员",
            "grants": [{**current, "scopeType": "organization", "organizationId": self.organization_id,
                        "basis": "仅机构"}],
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual((denied.status_code, denied.json()["code"]), (409, "LAST_ADMIN_PROTECTED"))
        denied_audit = self.one(
            "SELECT outcome, reason, actor_account_id, target_type, target_id, happened_at "
            "FROM audit_events WHERE request_id = %s", (denied.headers["X-Request-ID"],),
        )
        self.assertEqual(denied_audit["outcome"], "rejected")
        self.assertEqual(denied_audit["reason"], "LAST_ADMIN_PROTECTED")
        self.assertEqual(denied_audit["actor_account_id"], self.platform_account_id)
        self.assertEqual(denied_audit["target_type"], "tenant_member")
        self.assertIsNotNone(denied_audit["happened_at"])

        second_member, second_client = await self.create_active_member(
            "second-admin-" + secrets.token_hex(4), scope_type="organization",
        )
        second_url = f"/platform/tenants/{self.tenant_id}/members/{second_member}/grants"
        second_bundle = (await self.platform.get(second_url)).json()
        start, end = self.grant_period()
        granted = await self.platform.post(second_url, json={
            "grantRevision": second_bundle["grantRevision"], "roleId": self.role_id,
            "scopeType": "tenant", "organizationId": None, "storeId": None, "departmentId": None,
            "startsAt": start, "endsAt": end, "basis": "第二管理员全局授权",
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(granted.status_code, 200, granted.text)
        second_username = self.one(
            "SELECT username FROM tenant_members WHERE id = %s", (second_member,),
        )["username"]
        relogin = await second_client.post("/tenant/auth/login", json={
            "tenantCode": self.tenant_code, "username": second_username, "password": self.password,
        })
        self.assertEqual(relogin.status_code, 200, relogin.text)
        first_response_bundle = await self.tenant.get(
            "/tenant/members/" + self.tenant_member_id + "/grants",
        )
        self.assertEqual(first_response_bundle.status_code, 200, first_response_bundle.text)
        first_bundle = first_response_bundle.json()
        second_response_bundle = await second_client.get("/tenant/members/" + second_member + "/grants")
        self.assertEqual(second_response_bundle.status_code, 200, second_response_bundle.text)
        second_bundle = second_response_bundle.json()
        first_admin_grant = next(item for item in first_bundle["grants"]
                                 if item["role"]["code"] == "tenant_admin" and item["scopeType"] == "tenant"
                                 and item["status"] == "effective")
        second_admin_grant = next(item for item in second_bundle["grants"]
                                  if item["role"]["code"] == "tenant_admin" and item["scopeType"] == "tenant"
                                  and item["status"] == "effective")

        async def revoke(client, member_id: str, grant_id: str, revision: int):
            return await client.post(
                f"/tenant/members/{member_id}/grants/{grant_id}/revoke",
                json={"grantRevision": revision, "reason": "并发撤权"},
                headers={"Idempotency-Key": str(uuid4())},
            )

        first_response, second_response = await asyncio.gather(
            revoke(self.tenant, second_member, second_admin_grant["id"], second_bundle["grantRevision"]),
            revoke(second_client, self.tenant_member_id, first_admin_grant["id"], first_bundle["grantRevision"]),
        )
        statuses = (first_response.status_code, second_response.status_code)
        self.assertEqual(statuses.count(200), 1, f"{first_response.text} {second_response.text}")
        self.assertIn(401 if statuses[0] == 200 else statuses[0], {401, 409})
        self.assertEqual(self.one(
            "SELECT COUNT(DISTINCT member.id) AS total FROM tenant_members AS member "
            "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
            "AND grant_row.member_id = member.id JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id "
            "AND role.id = grant_row.role_id WHERE member.tenant_id = %s AND member.status = 'active' "
            "AND grant_row.status = 'active' AND grant_row.scope_type = 'tenant' "
            "AND grant_row.valid_from <= UTC_TIMESTAMP(6) AND grant_row.valid_until > UTC_TIMESTAMP(6) "
            "AND role.code = 'tenant_admin' AND role.status = 'active'", (self.tenant_id,),
        )["total"], 1)

        store_admin, store_client = await self.create_active_member(
            "store-admin-" + secrets.token_hex(4), scope_type="store", store_id=self.store_id,
        )
        out_of_scope = await store_client.post(
            f"/tenant/members/{store_admin}/grants", json={
                "grantRevision": 0, "roleId": self.role_id, "scopeType": "tenant",
                "organizationId": None, "storeId": None, "departmentId": None,
                "startsAt": start, "endsAt": end, "basis": "越权租户级",
            }, headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(
            (out_of_scope.status_code, out_of_scope.json()["code"]),
            (403, "SCOPE_EXPANSION_DENIED"),
        )

        second_store = await self.platform.post(f"/platform/tenants/{self.tenant_id}/stores", json={
            "organizationId": self.organization_id, "code": "STORE-B-" + secrets.token_hex(4),
            "name": "第二门店", "address": "测试地址二", "confirmedBy": "王五",
        })
        self.assertEqual(second_store.status_code, 201, second_store.text)
        mismatch = await self.platform.post(url, json={
            "grantRevision": self.one(
                "SELECT grant_revision FROM tenant_members WHERE id = %s", (self.tenant_member_id,),
            )["grant_revision"], "roleId": self.role_id, "scopeType": "department",
            "organizationId": self.organization_id, "storeId": second_store.json()["id"],
            "departmentId": self.department_id,
            "startsAt": start, "endsAt": end, "basis": "错配门店部门",
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual((mismatch.status_code, mismatch.json()["code"]), (404, "RESOURCE_NOT_FOUND"))

        other_code, other_tenant, other_member, _ = await self.create_tenant("other")
        cross = await self.platform.get(
            f"/platform/tenants/{self.tenant_id}/members/{other_member}/grants",
        )
        self.assertEqual((cross.status_code, cross.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        self.assertNotEqual(self.tenant_id, other_tenant)
        self.assertTrue(other_code)
