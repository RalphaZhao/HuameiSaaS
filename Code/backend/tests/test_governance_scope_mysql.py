import secrets
from uuid import uuid4

from tests.governance_support import GovernanceMySQLBase


class GovernanceScopeMySQLTests(GovernanceMySQLBase):
    async def _create_platform_role(self, code: str, actions: list[str]) -> dict:
        body = {
            "code": code, "name": code, "description": "范围测试角色",
            "surface": "platform", "tenantId": None, "actionCodes": actions, "version": 0,
        }
        preview = await self.platform.post("/platform/roles/new/preview", json=body)
        self.assertEqual(preview.status_code, 200, preview.text)
        created = await self.platform.post("/platform/roles", json={
            **body, "previewToken": preview.json()["previewToken"],
        })
        self.assertEqual(created.status_code, 201, created.text)
        return created.json()

    async def _create_tenant_role(self, tenant_id: str, code: str, actions: list[str]) -> dict:
        body = {
            "code": code, "name": code, "description": "租户范围测试角色",
            "surface": "tenant_custom", "tenantId": tenant_id,
            "actionCodes": actions, "version": 0,
        }
        preview = await self.platform.post("/platform/roles/new/preview", json=body)
        self.assertEqual(preview.status_code, 200, preview.text)
        created = await self.platform.post("/platform/roles", json={
            **body, "previewToken": preview.json()["previewToken"],
        })
        self.assertEqual(created.status_code, 201, created.text)
        return created.json()

    async def _create_scoped_platform_client(
        self, role_id: str, *, tenant_id: str, scope_type: str,
        organization_id: str, store_id: str | None = None,
        department_id: str | None = None,
    ):
        username = "scoped-" + secrets.token_hex(5)
        password = "Scoped!Pass" + secrets.token_hex(4)
        created = await self.platform.post("/platform/accounts", json={
            "username": username, "displayName": "范围账号", "contact": "scope@example.test",
            "initialPassword": password, "roleIds": [],
        }, headers={"Idempotency-Key": str(uuid4())})
        self.assertEqual(created.status_code, 201, created.text)
        account = created.json()
        bound = await self.platform.put(f'/platform/accounts/{account["id"]}/role-bindings', json={
            "version": account["version"], "reason": "范围测试绑定",
            "bindings": [{
                "roleId": role_id, "tenantId": tenant_id, "scopeType": scope_type,
                "organizationId": organization_id, "storeId": store_id,
                "departmentId": department_id,
            }],
        })
        self.assertEqual(bound.status_code, 200, bound.text)
        client = await self.client()
        login = await client.post("/auth/platform/login", json={
            "username": username, "password": password,
        })
        self.assertEqual(login.status_code, 200, login.text)
        return client, account

    async def test_store_scope_platform_actions_effective_check_and_grants(self) -> None:
        platform_role = await self._create_platform_role(
            "store-scope-" + secrets.token_hex(4),
            [
                "platform.tenant.read", "access.role.read", "access.effective.check",
                "tenant.organization.read", "tenant.organization.create", "tenant.organization.manage",
                "tenant.store.read", "tenant.store.manage", "tenant.department.read",
                "tenant.department.manage", "tenant.member.read", "tenant.member.grant.read",
                "tenant.member.grant.manage",
            ],
        )
        client, _ = await self._create_scoped_platform_client(
            platform_role["id"], tenant_id=self.tenant_id, scope_type="store",
            organization_id=self.organization_id, store_id=self.store_id,
        )
        detail = await client.get(f"/platform/tenants/{self.tenant_id}")
        self.assertEqual(detail.status_code, 200, detail.text)
        create_org = await client.post(f"/platform/tenants/{self.tenant_id}/organizations", json={
            "code": "DENIED-ORG", "name": "越权机构",
        })
        self.assertEqual((create_org.status_code, create_org.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        update_org = await client.patch(
            f"/platform/tenants/{self.tenant_id}/organizations/{self.organization_id}",
            json={"version": 1, "code": "DENIED-UPDATE", "name": "越权修改"},
        )
        self.assertEqual((update_org.status_code, update_org.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        create_store = await client.post(f"/platform/tenants/{self.tenant_id}/stores", json={
            "organizationId": self.organization_id, "code": "DENIED-STORE", "name": "越权门店",
            "address": "测试地址", "confirmedBy": "王五",
        })
        self.assertEqual((create_store.status_code, create_store.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        legal_department = await client.post(f"/platform/tenants/{self.tenant_id}/departments", json={
            "organizationId": self.organization_id, "storeId": self.store_id,
            "code": "LEGAL-DEPT-" + secrets.token_hex(3), "name": "合法部门", "scope": "store",
        })
        self.assertEqual(legal_department.status_code, 201, legal_department.text)
        second_store = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/stores", json={
                "organizationId": self.organization_id,
                "code": "OTHER-STORE-" + secrets.token_hex(3), "name": "其他门店",
                "address": "其他地址", "confirmedBy": "王五",
            },
        )
        self.assertEqual(second_store.status_code, 201, second_store.text)
        first_store_view = (await client.get(
            f"/platform/tenants/{self.tenant_id}/stores/{self.store_id}",
        )).json()
        same_store = await client.patch(
            f"/platform/tenants/{self.tenant_id}/stores/{self.store_id}", json={
                "version": first_store_view["version"], "organizationId": self.organization_id,
                "code": first_store_view["code"], "name": "本店合法更新",
                "address": first_store_view["address"], "confirmedBy": first_store_view["confirmedBy"],
            },
        )
        self.assertEqual(same_store.status_code, 200, same_store.text)
        other_store_view = (await self.platform.get(
            f'/platform/tenants/{self.tenant_id}/stores/{second_store.json()["id"]}',
        )).json()
        denied_other_store = await client.patch(
            f'/platform/tenants/{self.tenant_id}/stores/{second_store.json()["id"]}', json={
                "version": other_store_view["version"], "organizationId": self.organization_id,
                "code": other_store_view["code"], "name": "越权其他门店",
                "address": other_store_view["address"], "confirmedBy": other_store_view["confirmedBy"],
            },
        )
        self.assertEqual(
            (denied_other_store.status_code, denied_other_store.json()["code"]),
            (404, "RESOURCE_NOT_FOUND"),
        )
        second_org = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/organizations", json={
                "code": "OTHER-ORG-" + secrets.token_hex(3), "name": "其他机构",
            },
        )
        self.assertEqual(second_org.status_code, 201, second_org.text)
        migrate_store = await client.patch(
            f"/platform/tenants/{self.tenant_id}/stores/{self.store_id}", json={
                "version": same_store.json()["version"], "organizationId": second_org.json()["id"],
                "code": same_store.json()["code"], "name": "越权迁移机构",
                "address": same_store.json()["address"], "confirmedBy": same_store.json()["confirmedBy"],
            },
        )
        self.assertEqual((migrate_store.status_code, migrate_store.json()["code"]), (404, "RESOURCE_NOT_FOUND"))

        tenant_role = await self._create_tenant_role(
            self.tenant_id, "member-reader-" + secrets.token_hex(4), ["tenant.member.read"],
        )
        store_member, _ = await self.create_active_member(
            "scope-store-" + secrets.token_hex(4), role_id=tenant_role["id"],
            scope_type="store", store_id=self.store_id,
        )
        org_member, _ = await self.create_active_member(
            "scope-org-" + secrets.token_hex(4), role_id=tenant_role["id"],
            scope_type="organization",
        )
        bundle = await client.get(
            f"/platform/tenants/{self.tenant_id}/members/{store_member}/grants",
        )
        self.assertEqual(bundle.status_code, 200, bundle.text)
        start, end = self.grant_period()
        appended = await client.post(
            f"/platform/tenants/{self.tenant_id}/members/{store_member}/grants",
            json={
                "grantRevision": bundle.json()["grantRevision"], "roleId": tenant_role["id"],
                "scopeType": "store", "organizationId": self.organization_id,
                "storeId": self.store_id, "departmentId": None,
                "startsAt": start, "endsAt": end, "basis": "门店范围追加",
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(appended.status_code, 200, appended.text)
        allowed = await client.post(
            f"/platform/tenants/{self.tenant_id}/effective-permissions/check",
            json={
                "memberId": store_member, "actionCode": "tenant.member.read", "scopeType": "store",
                "organizationId": self.organization_id, "storeId": self.store_id,
            },
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertTrue(allowed.json()["allowed"])
        denied = await client.post(
            f"/platform/tenants/{self.tenant_id}/effective-permissions/check",
            json={"memberId": store_member, "actionCode": "tenant.member.read", "scopeType": "tenant"},
        )
        self.assertEqual(denied.status_code, 200, denied.text)
        self.assertFalse(denied.json()["allowed"])
        self.assertIn("SCOPE_NOT_VISIBLE", denied.json()["deniedReasons"])

        roles = await client.get(
            f"/access/roles?surface=tenant_custom&tenantId={self.tenant_id}&page=1&pageSize=100",
        )
        self.assertEqual(roles.status_code, 200, roles.text)
        filtered = next(item for item in roles.json()["items"] if item["id"] == tenant_role["id"])
        self.assertEqual(filtered["affectedMemberCount"], 1)
        members = await client.get(f'/access/roles/{tenant_role["id"]}/members')
        self.assertEqual(members.status_code, 200, members.text)
        self.assertEqual([item["memberId"] for item in members.json()["items"]], [store_member])
        self.assertNotIn(org_member, [item["memberId"] for item in members.json()["items"]])

    async def test_role_tenant_filtering_and_tenant_routes(self) -> None:
        second_code, second_tenant, _, _ = await self.create_tenant("role-other")
        first_role = await self._create_tenant_role(
            self.tenant_id, "tenant-a-" + secrets.token_hex(4), ["tenant.member.read"],
        )
        second_role = await self._create_tenant_role(
            second_tenant, "tenant-b-" + secrets.token_hex(4), ["tenant.member.read"],
        )
        platform_role = await self._create_platform_role(
            "tenant-role-reader-" + secrets.token_hex(4),
            ["platform.tenant.read", "access.action.read", "access.role.read"],
        )
        reader, _ = await self._create_scoped_platform_client(
            platform_role["id"], tenant_id=self.tenant_id, scope_type="tenant",
            organization_id=None,
        )
        listed = await reader.get("/access/roles?surface=tenant_custom&page=1&pageSize=100")
        self.assertEqual(listed.status_code, 200, listed.text)
        ids = {item["id"] for item in listed.json()["items"]}
        self.assertIn(first_role["id"], ids)
        self.assertNotIn(second_role["id"], ids)
        self.assertTrue(all(item["tenantId"] == self.tenant_id for item in listed.json()["items"]))
        forbidden = await reader.get(
            f"/access/roles?surface=tenant_custom&tenantId={second_tenant}&page=1&pageSize=20",
        )
        self.assertEqual((forbidden.status_code, forbidden.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        role_detail = await reader.get(f'/access/roles/{second_role["id"]}')
        self.assertEqual((role_detail.status_code, role_detail.json()["code"]), (404, "RESOURCE_NOT_FOUND"))

        global_role_id = "20000000-0000-4000-8000-000000000001"
        for path in (
            f"/access/roles/{global_role_id}",
            f"/access/roles/{global_role_id}/versions",
            f"/access/roles/{global_role_id}/members",
        ):
            response = await reader.get(path)
            self.assertEqual((response.status_code, response.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        global_status = await reader.post(f"/access/roles/{global_role_id}/status", json={
            "version": 1, "status": "disabled", "reason": "跨 surface",
        })
        self.assertEqual((global_status.status_code, global_status.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        global_update = await reader.patch(f"/platform/roles/{global_role_id}", json={
            "code": "platform_admin", "name": "越权修改", "description": "",
            "surface": "platform", "tenantId": None, "actionCodes": ["platform.tenant.read"],
            "version": 1, "previewToken": "invalid-preview-token",
        })
        self.assertEqual((global_update.status_code, global_update.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        tenant_global_detail = await self.tenant.get(f"/tenant/roles/{global_role_id}")
        self.assertEqual(
            (tenant_global_detail.status_code, tenant_global_detail.json()["code"]),
            (404, "RESOURCE_NOT_FOUND"),
        )
        global_admin_tenant_role = await self.platform.get(f'/access/roles/{first_role["id"]}')
        self.assertEqual(global_admin_tenant_role.status_code, 200, global_admin_tenant_role.text)

        actions = await self.tenant.get("/tenant/actions")
        self.assertEqual(actions.status_code, 200, actions.text)
        self.assertTrue(actions.json()["items"])
        self.assertTrue(all(item["surface"] == "tenant_template" for item in actions.json()["items"]))
        roles = await self.tenant.get("/tenant/roles?page=1&pageSize=100")
        self.assertEqual(roles.status_code, 200, roles.text)
        self.assertIn(self.role_id, {item["id"] for item in roles.json()["items"]})
        self.assertIn(first_role["id"], {item["id"] for item in roles.json()["items"]})
        self.assertTrue(all(item["tenantId"] == self.tenant_id for item in roles.json()["items"]))
        self.assertNotIn(second_role["id"], {item["id"] for item in roles.json()["items"]})
        templates = await self.tenant.get(
            "/tenant/roles?surface=tenant_template&page=1&pageSize=100",
        )
        self.assertEqual(templates.status_code, 200, templates.text)
        self.assertIn(self.role_id, {item["id"] for item in templates.json()["items"]})
        self.assertTrue(all(item["surface"] == "tenant_template" for item in templates.json()["items"]))
        custom = await self.tenant.get(
            "/tenant/roles?surface=tenant_custom&page=1&pageSize=100",
        )
        self.assertEqual(custom.status_code, 200, custom.text)
        self.assertIn(first_role["id"], {item["id"] for item in custom.json()["items"]})
        self.assertTrue(all(item["surface"] == "tenant_custom" for item in custom.json()["items"]))
        invalid_surface = await self.tenant.get("/tenant/roles?surface=platform")
        self.assertEqual(
            (invalid_surface.status_code, invalid_surface.json()["code"]),
            (422, "VALIDATION_ERROR"),
        )
        self.assertNotEqual(second_code, self.tenant_code)

    async def test_builtin_role_actions_and_role_code_conflict(self) -> None:
        built_in = await self.platform.get("/access/roles/20000000-0000-4000-8000-000000000001")
        self.assertEqual(built_in.status_code, 200, built_in.text)
        built = built_in.json()
        body = {
            "code": built["code"], "name": built["name"], "description": "允许修改说明",
            "surface": "platform", "tenantId": None,
            "actionCodes": built["actionCodes"][:-1], "version": built["version"],
        }
        preview = await self.platform.post("/platform/roles/20000000-0000-4000-8000-000000000001/preview", json=body)
        self.assertEqual(preview.status_code, 200, preview.text)
        rejected = await self.platform.patch(
            "/platform/roles/20000000-0000-4000-8000-000000000001",
            json={**body, "previewToken": preview.json()["previewToken"]},
        )
        self.assertEqual((rejected.status_code, rejected.json()["code"]), (409, "BUILT_IN_ROLE_PROTECTED"))
        audit = self.one(
            "SELECT outcome, reason, request_id FROM audit_events WHERE request_id = %s",
            (rejected.headers["X-Request-ID"],),
        )
        self.assertEqual((audit["outcome"], audit["reason"]), ("rejected", "BUILT_IN_ROLE_PROTECTED"))

        first = await self._create_platform_role(
            "conflict-a-" + secrets.token_hex(4), ["access.action.read"],
        )
        second = await self._create_platform_role(
            "conflict-b-" + secrets.token_hex(4), ["access.action.read"],
        )
        update = {
            "code": second["code"], "name": first["name"], "description": first["description"],
            "surface": "platform", "tenantId": None,
            "actionCodes": first["actionCodes"], "version": first["version"],
        }
        conflict_preview = await self.platform.post(f'/platform/roles/{first["id"]}/preview', json=update)
        self.assertEqual(conflict_preview.status_code, 200, conflict_preview.text)
        conflict = await self.platform.patch(f'/platform/roles/{first["id"]}', json={
            **update, "previewToken": conflict_preview.json()["previewToken"],
        })
        self.assertEqual((conflict.status_code, conflict.json()["code"]), (409, "ROLE_CONFLICT"))
        conflict_audit = self.one(
            "SELECT outcome, reason FROM audit_events WHERE request_id = %s",
            (conflict.headers["X-Request-ID"],),
        )
        self.assertEqual((conflict_audit["outcome"], conflict_audit["reason"]), ("rejected", "ROLE_CONFLICT"))


    async def test_dual_cookie_route_domains_and_tenant_role_subroutes(self) -> None:
        combined = await self.client()
        platform_login = await combined.post("/auth/platform/login", json={
            "username": self.platform_username, "password": self.password,
        })
        tenant_login = await combined.post("/tenant/auth/login", json={
            "tenantCode": self.tenant_code, "username": self.tenant_username,
            "password": self.password,
        })
        self.assertEqual(platform_login.status_code, 200, platform_login.text)
        self.assertEqual(tenant_login.status_code, 200, tenant_login.text)

        tenant_roles = await combined.get("/tenant/roles?page=1&pageSize=100")
        self.assertEqual(tenant_roles.status_code, 200, tenant_roles.text)
        self.assertTrue(all(item["tenantId"] == self.tenant_id for item in tenant_roles.json()["items"]))
        options = await combined.get("/tenant/roles/options")
        self.assertEqual(options.status_code, 200, options.text)
        self.assertIn(self.role_id, {item["id"] for item in options.json()["items"]})
        self.assertTrue(all(item["status"] == "active" for item in options.json()["items"]))
        members = await combined.get(f"/tenant/roles/{self.role_id}/members")
        self.assertEqual(members.status_code, 200, members.text)
        self.assertIn(self.tenant_member_id, {str(item["memberId"]) for item in members.json()["items"]})
        versions = await combined.get(f"/tenant/roles/{self.role_id}/versions")
        self.assertEqual(versions.status_code, 200, versions.text)
        self.assertTrue(versions.json()["items"])
        actions = await combined.get("/tenant/actions")
        self.assertEqual(actions.status_code, 200, actions.text)
        self.assertTrue(all(item["surface"] == "tenant_template" for item in actions.json()["items"]))

        platform_roles = await combined.get("/access/roles?surface=platform&page=1&pageSize=100")
        self.assertEqual(platform_roles.status_code, 200, platform_roles.text)
        self.assertTrue(all(item["tenantId"] is None for item in platform_roles.json()["items"]))
        global_role_id = "20000000-0000-4000-8000-000000000001"
        cross_surface = await combined.get(f"/tenant/roles/{global_role_id}")
        self.assertEqual((cross_surface.status_code, cross_surface.json()["code"]), (404, "RESOURCE_NOT_FOUND"))
        self.assertEqual((await self.tenant.get("/access/roles")).status_code, 401)
        self.assertEqual((await self.tenant.get("/platform/roles")).status_code, 401)
        self.assertEqual((await self.platform.get("/tenant/roles")).status_code, 401)

        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE platform_accounts SET auth_epoch = auth_epoch + 1 WHERE id = %s",
                (self.platform_account_id,),
            )
        stale_platform = await combined.get("/access/roles")
        self.assertEqual(
            (stale_platform.status_code, stale_platform.json()["code"]),
            (401, "AUTH_EPOCH_STALE"),
        )
        self.assertEqual((await combined.get("/tenant/roles")).status_code, 200)
        relogin = await combined.post("/auth/platform/login", json={
            "username": self.platform_username, "password": self.password,
        })
        self.assertEqual(relogin.status_code, 200, relogin.text)
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_members SET auth_epoch = auth_epoch + 1 WHERE id = %s",
                (self.tenant_member_id,),
            )
        stale_tenant = await combined.get("/tenant/roles")
        self.assertEqual(
            (stale_tenant.status_code, stale_tenant.json()["code"]),
            (401, "AUTH_EPOCH_STALE"),
        )
        self.assertEqual((await combined.get("/access/roles")).status_code, 200)


    async def test_tenant_role_options_aggregate_more_than_one_hundred(self) -> None:
        rows = []
        for index in range(120):
            rows.append((
                str(__import__("uuid").uuid4()), self.tenant_id,
                f"OPTION-{index:03d}-{secrets.token_hex(3)}", f"选项角色 {index}",
                "批量选项测试", 1, "active", "tenant_custom",
            ))
        with self.database.transaction() as connection, connection.cursor() as cursor:
            for row in rows:
                cursor.execute(
                    "INSERT INTO tenant_roles (id, tenant_id, code, name, description, version, "
                    "status, created_at, surface) VALUES (%s, %s, %s, %s, %s, %s, %s, "
                    "UTC_TIMESTAMP(6), %s)",
                    row,
                )
        options = await self.tenant.get("/tenant/roles/options")
        self.assertEqual(options.status_code, 200, options.text)
        self.assertGreaterEqual(options.json()["total"], 121)
        self.assertGreater(len(options.json()["items"]), 100)
        self.assertEqual(options.json()["pageSize"], 500)
        self.assertIn(self.role_id, {item["id"] for item in options.json()["items"]})
        self.assertEqual(
            {item["surface"] for item in options.json()["items"]},
            {"tenant_template", "tenant_custom"},
        )
        second_page = await self.tenant.get("/tenant/roles/options?page=2&pageSize=50")
        self.assertEqual(second_page.status_code, 200, second_page.text)
        self.assertEqual(len(second_page.json()["items"]), 50)
        self.assertEqual(second_page.json()["total"], options.json()["total"])
