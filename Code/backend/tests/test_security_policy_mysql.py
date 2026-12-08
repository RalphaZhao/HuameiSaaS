from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.cli import assign_platform_role, create_platform_account
from tests.governance_support import GovernanceMySQLBase


POLICY_FIELDS = (
    "idleTimeoutMinutes", "absoluteTimeoutMinutes", "abnormalThreshold",
    "abnormalWindowMinutes", "lockoutMinutes", "adminReviewMode", "reauthMethod",
    "reauthTtlSeconds", "recoveryTtlSeconds", "reauthMaxAttempts", "recoveryEnabled",
)


def policy_input(policy: dict, version: int, **overrides) -> dict:
    body = {"version": version, **{key: policy[key] for key in POLICY_FIELDS}}
    body.update(overrides)
    return body


class SecurityPolicyMySQLTests(GovernanceMySQLBase):
    async def test_policy_isolation_update_and_version(self) -> None:
        platform_response = await self.platform.get("/platform/security/policy")
        tenant_response = await self.tenant.get("/tenant/security/policy")
        self.assertEqual(platform_response.status_code, 200, platform_response.text)
        self.assertEqual(tenant_response.status_code, 200, tenant_response.text)
        platform = platform_response.json()
        tenant = tenant_response.json()
        self.assertEqual(platform["scopeKind"], "platform")
        self.assertEqual(tenant["tenantId"], self.tenant_id)
        self.assertGreaterEqual(platform["version"], 1)

        platform_proof = await self.reauth_proof(
            self.platform, "platform", "platform.security.policy.manage",
            "security_policy", platform["id"], platform["version"],
        )
        updated = await self.platform.put("/platform/security/policy", headers={
            "X-Reauth-Proof": platform_proof,
        }, json={
            "version": platform["version"], "idleTimeoutMinutes": 20, "absoluteTimeoutMinutes": 240,
            "abnormalThreshold": 4, "abnormalWindowMinutes": 10, "lockoutMinutes": 20,
            "adminReviewMode": "required", "reauthMethod": "password",
            "reauthTtlSeconds": 240, "recoveryTtlSeconds": 600,
            "reauthMaxAttempts": 4, "recoveryEnabled": True,
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["version"], platform["version"] + 1)
        stale = await self.platform.put(
            "/platform/security/policy", json=policy_input(updated.json(), platform["version"]),
        )
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "VERSION_CONFLICT"))

        tenant_proof = await self.reauth_proof(
            self.tenant, "tenant", "tenant.security.policy.manage",
            "security_policy", tenant["id"], tenant["version"],
        )
        tenant_updated = await self.tenant.put("/tenant/security/policy", headers={
            "X-Reauth-Proof": tenant_proof,
        }, json=policy_input(
            tenant, tenant["version"], idleTimeoutMinutes=15, absoluteTimeoutMinutes=120,
            abnormalThreshold=3, abnormalWindowMinutes=5, lockoutMinutes=5,
        ))
        self.assertEqual(tenant_updated.status_code, 200, tenant_updated.text)
        self.assertEqual(tenant_updated.json()["version"], tenant["version"] + 1)
        self.assertEqual((await self.platform.get("/platform/security/policy")).json()["version"], updated.json()["version"])

        _, other_tenant, _, _ = await self.create_tenant("policy-other")
        other_policy = await self.platform.get(
            f"/platform/tenants/{other_tenant}/security/policy",
        )
        self.assertEqual(other_policy.status_code, 200, other_policy.text)
        self.assertEqual(other_policy.json()["version"], 1)
        self.assertEqual(other_policy.json()["idleTimeoutMinutes"], 30)

    async def test_policy_timeout_and_login_limit_take_effect_immediately(self) -> None:
        policy = (await self.platform.get("/platform/security/policy")).json()
        proof = await self.reauth_proof(
            self.platform, "platform", "platform.security.policy.manage",
            "security_policy", policy["id"], policy["version"],
        )
        updated = await self.platform.put("/platform/security/policy", headers={
            "X-Reauth-Proof": proof,
        }, json={
            "version": policy["version"], "idleTimeoutMinutes": 5, "absoluteTimeoutMinutes": 10,
            "abnormalThreshold": 3, "abnormalWindowMinutes": 5, "lockoutMinutes": 5,
            "adminReviewMode": "off", "reauthMethod": "password",
            "reauthTtlSeconds": 120, "recoveryTtlSeconds": 300,
            "reauthMaxAttempts": 3, "recoveryEnabled": True,
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE platform_sessions SET last_seen_at = UTC_TIMESTAMP(6) - INTERVAL 6 MINUTE "
                "WHERE account_id = %s",
                (self.platform_account_id,),
            )
        self.assertEqual((await self.platform.get("/auth/me")).status_code, 401)

        attacker = await self.client()
        statuses = []
        for _ in range(4):
            response = await attacker.post("/auth/platform/login", json={
                "username": self.platform_username, "password": "wrong-password",
            })
            statuses.append((response.status_code, response.json().get("code")))
        self.assertEqual(statuses[:3], [(401, "INVALID_CREDENTIALS")] * 3)
        self.assertEqual(statuses[3], (429, "LOGIN_RATE_LIMITED"))

    async def test_reauth_proof_once_missing_and_policy_version_stale(self) -> None:
        policy = (await self.platform.get("/platform/security/policy")).json()
        missing_payload = policy_input(policy, policy["version"], idleTimeoutMinutes=25, absoluteTimeoutMinutes=60)
        missing = await self.platform.put("/platform/security/policy", json=missing_payload)
        self.assertEqual(
            (missing.status_code, missing.json()["code"]), (428, "REAUTH_REQUIRED"),
            f"{missing.text} payload={missing_payload}",
        )
        proof = await self.reauth_proof(
            self.platform, "platform", "platform.security.policy.manage",
            "security_policy", policy["id"], policy["version"],
        )
        first = await self.platform.put("/platform/security/policy", headers={
            "X-Reauth-Proof": proof,
        }, json=policy_input(policy, policy["version"], idleTimeoutMinutes=25, absoluteTimeoutMinutes=60))
        self.assertEqual(first.status_code, 200, first.text)
        replay = await self.platform.put("/platform/security/policy", headers={
            "X-Reauth-Proof": proof,
        }, json=policy_input(first.json(), first.json()["version"], idleTimeoutMinutes=20, absoluteTimeoutMinutes=60))
        self.assertEqual((replay.status_code, replay.json()["code"]), (409, "REAUTH_PROOF_USED"))
        proof_row = self.one(
            "SELECT proof_hash, status FROM reauth_challenges WHERE proof_hash = UNHEX(SHA2(%s, 256))",
            (proof,),
        )
        self.assertEqual(proof_row["status"], "used")
        self.assertEqual(len(proof_row["proof_hash"]), 32)
        self.assertNotEqual(proof_row["proof_hash"], proof.encode())

        challenge = await self.platform.post("/auth/reauth/challenges", json={
            "surface": "platform", "action": "platform.session.revoke",
            "resourceType": "account_sessions", "resourceId": self.platform_account_id,
        })
        wrong = await self.platform.post(
            f'/auth/reauth/challenges/{challenge.json()["id"]}/verify',
            json={"challengeId": challenge.json()["id"], "password": "Wrong!Pass1234"},
        )
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (401, "REAUTH_INVALID_CREDENTIALS"))

    async def test_recovery_uniform_and_old_sessions_invalidated(self) -> None:
        from pathlib import Path
        from tempfile import TemporaryDirectory
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app.state.recovery_service._settings.recovery_delivery_dir = temp.name
        known = await self.platform.post("/auth/recovery/requests", json={
            "scope": "platform", "username": self.platform_username,
        })
        unknown = await self.platform.post("/auth/recovery/requests", json={
            "scope": "platform", "username": "unknown-" + uuid4().hex,
        })
        self.assertEqual(known.status_code, 202)
        self.assertEqual(unknown.status_code, 202)
        self.assertEqual(known.json(), unknown.json())
        files = list(Path(temp.name).glob("recovery-*.txt"))
        self.assertEqual(len(files), 1)
        token = files[0].read_text(encoding="utf-8")
        row = self.one(
            "SELECT token_hash FROM password_recovery_requests WHERE token_hash = UNHEX(SHA2(%s, 256))",
            (token,),
        )
        self.assertEqual(len(row["token_hash"]), 32)
        self.assertNotEqual(row["token_hash"], token.encode())

        second = await self.platform.post("/auth/recovery/requests", json={
            "scope": "platform", "username": self.platform_username,
        })
        self.assertEqual(second.status_code, 202)
        first_request_id = files[0].stem.removeprefix("recovery-")
        second_files = [
            item for item in Path(temp.name).glob("recovery-*.txt")
            if item.stem.removeprefix("recovery-") != first_request_id
        ]
        other_token = second_files[0].read_text(encoding="utf-8")
        completed = await self.platform.post("/auth/recovery/complete", json={
            "token": token, "newPassword": "Recovered!Pass123",
        })
        self.assertEqual(completed.status_code, 204, completed.text)
        self.assertEqual((await self.platform.get("/auth/me")).status_code, 401)
        self.assertEqual(self.one(
            "SELECT status FROM password_recovery_requests WHERE token_hash = UNHEX(SHA2(%s, 256))",
            (other_token,),
        )["status"], "revoked")
        reuse = await self.platform.post("/auth/recovery/complete", json={
            "token": token, "newPassword": "Another!Pass123",
        })
        self.assertEqual((reuse.status_code, reuse.json()["code"]), (409, "RECOVERY_TOKEN_USED"))
        relogin = await self.client()
        self.assertEqual((await relogin.post("/auth/platform/login", json={
            "username": self.platform_username, "password": "Recovered!Pass123",
        })).status_code, 200)

    async def test_reauth_attempt_persistence_expiry_and_failure_audit(self) -> None:
        challenge = await self.platform.post("/auth/reauth/challenges", json={
            "surface": "platform", "action": "platform.session.revoke",
            "resourceType": "account_sessions", "resourceId": self.platform_account_id,
        })
        self.assertEqual(challenge.status_code, 201, challenge.text)
        challenge_id = challenge.json()["id"]
        wrong_request_id = str(uuid4())
        wrong = await self.platform.post(
            f"/auth/reauth/challenges/{challenge_id}/verify",
            headers={"X-Request-ID": wrong_request_id},
            json={"challengeId": challenge_id, "password": "Wrong!Pass1234"},
        )
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (401, "REAUTH_INVALID_CREDENTIALS"))
        stored = self.one(
            "SELECT status, attempts FROM reauth_challenges WHERE id = %s", (challenge_id,),
        )
        self.assertEqual((stored["status"], stored["attempts"]), ("pending", 1))
        failure_audit = self.one(
            "SELECT actor_type, actor_account_id, target_type, target_id, outcome, reason, "
            "happened_at FROM audit_events WHERE request_id = %s AND action = 'auth.reauth.verify'",
            (wrong_request_id,),
        )
        self.assertEqual(failure_audit["actor_type"], "platform")
        self.assertEqual(failure_audit["actor_account_id"], self.platform_account_id)
        self.assertEqual((failure_audit["target_type"], failure_audit["target_id"]), (
            "reauth_challenge", challenge_id,
        ))
        self.assertEqual((failure_audit["outcome"], failure_audit["reason"]), (
            "denied", "REAUTH_INVALID_CREDENTIALS",
        ))
        self.assertIsNotNone(failure_audit["happened_at"])

        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reauth_challenges SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND "
                "WHERE id = %s",
                (challenge_id,),
            )
        expired_id = str(uuid4())
        expired = await self.platform.post(
            f"/auth/reauth/challenges/{challenge_id}/verify",
            headers={"X-Request-ID": expired_id},
            json={"challengeId": challenge_id, "password": self.password},
        )
        self.assertEqual((expired.status_code, expired.json()["code"]), (
            410, "REAUTH_CHALLENGE_EXPIRED",
        ))
        executed_audit = self.one(
            "SELECT outcome, reason FROM audit_events WHERE request_id = %s "
            "AND action = 'auth.reauth.verify'",
            (expired_id,),
        )
        self.assertEqual((executed_audit["outcome"], executed_audit["reason"]), (
            "denied", "REAUTH_CHALLENGE_EXPIRED",
        ))

    async def test_reauth_proof_policy_stale_and_expiry(self) -> None:
        policy = (await self.platform.get("/platform/security/policy")).json()
        pending = await self.platform.post("/auth/reauth/challenges", json={
            "surface": "platform", "action": "platform.security.policy.manage",
            "resourceType": "security_policy", "resourceId": policy["id"],
            "resourceVersion": policy["version"],
        })
        update_proof = await self.reauth_proof(
            self.platform, "platform", "platform.security.policy.manage",
            "security_policy", policy["id"], policy["version"],
        )
        updated = await self.platform.put("/platform/security/policy", headers={
            "X-Reauth-Proof": update_proof,
        }, json=policy_input(policy, policy["version"], idleTimeoutMinutes=25, absoluteTimeoutMinutes=90))
        self.assertEqual(updated.status_code, 200, updated.text)
        stale = await self.platform.post(
            f'/auth/reauth/challenges/{pending.json()["id"]}/verify',
            json={"challengeId": pending.json()["id"], "password": self.password},
        )
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "REAUTH_PROOF_STALE"))

        current = updated.json()
        expiring = await self.platform.post("/auth/reauth/challenges", json={
            "surface": "platform", "action": "platform.security.policy.manage",
            "resourceType": "security_policy", "resourceId": current["id"],
            "resourceVersion": current["version"],
        })
        verified = await self.platform.post(
            f'/auth/reauth/challenges/{expiring.json()["id"]}/verify',
            json={"challengeId": expiring.json()["id"], "password": self.password},
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reauth_challenges SET proof_expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND "
                "WHERE id = %s",
                (expiring.json()["id"],),
            )
        expired = await self.platform.put("/platform/security/policy", headers={
            "X-Reauth-Proof": verified.json()["proof"],
        }, json=policy_input(current, current["version"], idleTimeoutMinutes=20, absoluteTimeoutMinutes=90))
        self.assertEqual((expired.status_code, expired.json()["code"]), (410, "REAUTH_PROOF_EXPIRED"))

    async def test_tenant_recovery_uniform_expiry_and_password_reset(self) -> None:
        from pathlib import Path
        from tempfile import TemporaryDirectory
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app.state.recovery_service._settings.recovery_delivery_dir = temp.name

        capabilities = await self.platform.get(
            "/auth/recovery/capabilities", params={"tenantCode": self.tenant_code},
        )
        self.assertEqual(capabilities.status_code, 200, capabilities.text)
        self.assertTrue(capabilities.json()["enabled"])
        known = await self.platform.post("/auth/recovery/requests", json={
            "scope": "tenant", "tenantCode": self.tenant_code, "username": self.tenant_username,
        })
        unknown = await self.platform.post("/auth/recovery/requests", json={
            "scope": "tenant", "tenantCode": self.tenant_code,
            "username": "missing-" + uuid4().hex,
        })
        self.assertEqual((known.status_code, unknown.status_code), (202, 202))
        self.assertEqual(known.json(), unknown.json())
        files = list(Path(temp.name).glob("recovery-*.txt"))
        self.assertEqual(len(files), 1)
        first_token = files[0].read_text(encoding="utf-8")
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE password_recovery_requests SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND "
                "WHERE token_hash = UNHEX(SHA2(%s, 256))",
                (first_token,),
            )
        expired_id = str(uuid4())
        expired = await self.platform.post(
            "/auth/recovery/complete", headers={"X-Request-ID": expired_id},
            json={"token": first_token, "newPassword": "TenantRecovered!123"},
        )
        self.assertEqual((expired.status_code, expired.json()["code"]), (410, "RECOVERY_TOKEN_EXPIRED"))
        audit = self.one(
            "SELECT outcome, reason FROM audit_events WHERE request_id = %s "
            "AND action = 'auth.recovery.complete'",
            (expired_id,),
        )
        self.assertEqual((audit["outcome"], audit["reason"]), (
            "rejected", "RECOVERY_TOKEN_EXPIRED",
        ))

        await self.platform.post("/auth/recovery/requests", json={
            "scope": "tenant", "tenantCode": self.tenant_code, "username": self.tenant_username,
        })
        newer = [
            item for item in Path(temp.name).glob("recovery-*.txt") if item != files[0]
        ]
        self.assertEqual(len(newer), 1)
        token = newer[0].read_text(encoding="utf-8")
        completed = await self.platform.post("/auth/recovery/complete", json={
            "token": token, "newPassword": "TenantRecovered!123",
        })
        self.assertEqual(completed.status_code, 204, completed.text)
        self.assertEqual((await self.tenant.get("/tenant/auth/me")).status_code, 401)
        relogin = await self.client()
        login = await relogin.post("/tenant/auth/login", json={
            "tenantCode": self.tenant_code, "username": self.tenant_username,
            "password": "TenantRecovered!123",
        })
        self.assertEqual(login.status_code, 200, login.text)

    async def test_narrow_scope_cannot_read_tenant_policy_audit_or_export(self) -> None:
        _, narrow_client = await self.create_active_member(
            "narrow-security-" + uuid4().hex[:8], scope_type="store",
            store_id=self.store_id,
        )
        policy = await narrow_client.get("/tenant/security/policy")
        self.assertEqual((policy.status_code, policy.json()["code"]), (
            404, "RESOURCE_NOT_FOUND",
        ))
        audit = await narrow_client.get("/tenant/audit-events")
        self.assertEqual((audit.status_code, audit.json()["code"]), (
            404, "RESOURCE_NOT_FOUND",
        ))
        export = await narrow_client.post(
            "/tenant/exports/audit-events", json={},
            headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual((export.status_code, export.json()["code"]), (
            404, "RESOURCE_NOT_FOUND",
        ))

    async def test_admin_session_scope_and_revoke_once(self) -> None:
        second_name = "session-target-" + uuid4().hex[:8]
        create_platform_account(self.database, second_name, "会话目标", self.password)
        assign_platform_role(self.database, second_name, "platform_operator")
        target = await self.client()
        self.assertEqual((await target.post("/auth/platform/login", json={
            "username": second_name, "password": self.password,
        })).status_code, 200)
        target_id = self.one("SELECT id FROM platform_accounts WHERE username = %s", (second_name,))["id"]
        listed = await self.platform.get(f"/platform/accounts/{target_id}/sessions")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertGreaterEqual(len(listed.json()["items"]), 1)
        no_proof = await self.platform.post(
            f"/platform/accounts/{target_id}/sessions/revoke-all",
            json={"reason": "范围回收"},
        )
        self.assertEqual((no_proof.status_code, no_proof.json()["code"]), (428, "REAUTH_REQUIRED"))
        proof = await self.reauth_proof(
            self.platform, "platform", "platform.session.revoke",
            "account_sessions", target_id,
        )
        revoked = await self.platform.post(
            f"/platform/accounts/{target_id}/sessions/revoke-all",
            headers={"X-Reauth-Proof": proof}, json={"reason": "范围回收"},
        )
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertGreaterEqual(revoked.json()["revokedCount"], 1)
        self.assertEqual((await target.get("/auth/me")).status_code, 401)

        member_id, member_client = await self.create_active_member(
            "session-member-" + uuid4().hex[:8],
        )
        member_sessions = await self.platform.get(
            f"/platform/tenants/{self.tenant_id}/members/{member_id}/sessions",
        )
        self.assertEqual(member_sessions.status_code, 200, member_sessions.text)
        self.assertGreaterEqual(len(member_sessions.json()["items"]), 1)
        _, other_tenant_id, _, _ = await self.create_tenant("session-other")
        cross_tenant = await self.platform.get(
            f"/platform/tenants/{other_tenant_id}/members/{member_id}/sessions",
        )
        self.assertEqual((cross_tenant.status_code, cross_tenant.json()["code"]), (
            404, "RESOURCE_NOT_FOUND",
        ))
        member_proof = await self.reauth_proof(
            self.platform, "platform", "tenant.session.revoke",
            "member_sessions", member_id,
        )
        member_revoked = await self.platform.post(
            f"/platform/tenants/{self.tenant_id}/members/{member_id}/sessions/revoke-all",
            headers={"X-Reauth-Proof": member_proof}, json={"reason": "成员设备回收"},
        )
        self.assertEqual(member_revoked.status_code, 200, member_revoked.text)
        self.assertGreaterEqual(member_revoked.json()["revokedCount"], 1)
        self.assertEqual((await member_client.get("/tenant/auth/me")).status_code, 401)

