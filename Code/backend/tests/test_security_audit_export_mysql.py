import csv
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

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


class SecurityAuditExportMySQLTests(GovernanceMySQLBase):
    async def test_audit_filters_scope_detail_and_missing_snapshot(self) -> None:
        tenant_policy = (await self.tenant.get("/tenant/security/policy")).json()["policy"]
        proof = await self.reauth_proof(
            self.tenant, "tenant", "tenant.security.policy.manage",
            "security_policy", tenant_policy["id"], tenant_policy["version"],
        )
        updated = await self.tenant.put("/tenant/security/policy", headers={
            "X-Reauth-Proof": proof,
        }, json=policy_input(tenant_policy, tenant_policy["version"], idleTimeoutMinutes=10, absoluteTimeoutMinutes=60))
        self.assertEqual(updated.status_code, 200, updated.text)
        await self.create_tenant("audit-other")
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO audit_events "
                "(request_id, actor_type, tenant_id, action, target_type, target_id, outcome, "
                "snapshot_status, happened_at) VALUES (%s, 'system', NULL, 'test.platform.event', "
                "'system', 'platform', 'success', 'missing', UTC_TIMESTAMP(6))",
                (str(uuid4()),),
            )
            platform_event_id = cursor.lastrowid

        platform_list = await self.platform.get("/platform/audit-events?page=1&pageSize=100")
        self.assertEqual(platform_list.status_code, 200, platform_list.text)
        self.assertTrue(all(isinstance(item["id"], str) for item in platform_list.json()["items"]))
        self.assertTrue(any(item["action"] == "test.platform.event" for item in platform_list.json()["items"]))
        tenant_list = await self.tenant.get("/tenant/audit-events?page=1&pageSize=100")
        self.assertEqual(tenant_list.status_code, 200, tenant_list.text)
        self.assertTrue(all(item["tenantId"] == self.tenant_id for item in tenant_list.json()["items"]))
        self.assertFalse(any(item["action"] == "test.platform.event" for item in tenant_list.json()["items"]))
        self.assertEqual(tenant_list.json()["permissions"], {
            "canRead": True, "canExport": True,
        })
        self.assertEqual(platform_list.json()["permissions"], {
            "canRead": True, "canExport": True,
        })
        filtered = await self.tenant.get(
            "/tenant/audit-events?action=tenant.security.policy.manage&pageSize=20",
        )
        self.assertEqual(filtered.status_code, 200, filtered.text)
        event = filtered.json()["items"][0]
        detail = await self.tenant.get(f'/tenant/audit-events/{event["id"]}')
        self.assertEqual(detail.status_code, 200, detail.text)
        body = detail.json()
        self.assertEqual(body["snapshotStatus"], "complete")
        self.assertIn("beforeValues", body["fullSnapshot"])
        self.assertIn("afterValues", body["fullSnapshot"])
        self.assertEqual(body["policyVersion"], updated.json()["policy"]["version"])
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO audit_events "
                "(request_id, actor_type, tenant_id, action, target_type, target_id, outcome, "
                "before_data, after_data, snapshot_status, role_versions, authorization_snapshot, "
                "policy_version, happened_at) VALUES "
                "(%s, 'tenant', %s, 'test.snapshot.filter', 'member', 'member-1', 'success', "
                "%s, %s, 'complete', %s, %s, %s, UTC_TIMESTAMP(6))",
                (
                    str(uuid4()), self.tenant_id, json.dumps({"version": 1}),
                    json.dumps({"version": 2}), json.dumps([77, 78]),
                    json.dumps({
                        "scopes": [{"scopeType": "organization", "validUntil": "2030-12-31"}],
                    }), 9,
                ),
            )
            cursor.execute(
                "INSERT INTO audit_events "
                "(request_id, actor_type, tenant_id, action, target_type, target_id, outcome, "
                "snapshot_status, happened_at) VALUES "
                "(%s, 'system', %s, 'test.rejected.event', 'member', 'member-2', "
                "'rejected', 'missing', UTC_TIMESTAMP(6))",
                (str(uuid4()), self.tenant_id),
            )
        now = datetime.now(UTC)
        rejected = await self.tenant.get("/tenant/audit-events", params={
            "action": "test.rejected.event", "outcome": "rejected",
            "from": (now - timedelta(days=1)).isoformat(),
            "to": (now + timedelta(days=1)).isoformat(),
        })
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["total"], 1)
        self.assertEqual(rejected.json()["items"][0]["outcome"], "rejected")
        filtered_snapshot = await self.tenant.get(
            "/tenant/audit-events?roleVersion=77&policyVersion=9&snapshotStatus=complete",
        )
        self.assertEqual(filtered_snapshot.status_code, 200, filtered_snapshot.text)
        self.assertEqual(filtered_snapshot.json()["total"], 1)
        snapshot_event = filtered_snapshot.json()["items"][0]
        self.assertEqual(snapshot_event["action"], "test.snapshot.filter")
        snapshot_detail = await self.tenant.get(
            f'/tenant/audit-events/{snapshot_event["id"]}',
        )
        self.assertEqual(snapshot_detail.status_code, 200, snapshot_detail.text)
        self.assertEqual(snapshot_detail.json()["roleVersions"], [77, 78])
        self.assertEqual(snapshot_detail.json()["policyVersion"], 9)
        self.assertEqual(
            snapshot_detail.json()["authorizationSnapshot"]["scopes"][0]["scopeType"],
            "organization",
        )
        platform_detail = await self.platform.get(f"/platform/audit-events/{platform_event_id}")
        self.assertEqual(platform_detail.status_code, 200, platform_detail.text)
        self.assertEqual(platform_detail.json()["snapshotStatus"], "missing")
        self.assertIsNone(platform_detail.json()["beforeValues"])
        cross = await self.tenant.get(f"/platform/audit-events/{platform_event_id}")
        self.assertEqual(cross.status_code, 401)

    async def test_export_replay_download_once_revoke_expiry_and_formula(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app.state.settings.export_dir = temp.name
        self.app.state.export_service._settings.export_dir = temp.name
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE tenant_members SET display_name = %s WHERE tenant_id = %s AND id = %s",
                ("=SUM(1,1)", self.tenant_id, self.tenant_member_id),
            )
        key = str(uuid4())
        missing = await self.platform.post(
            "/platform/exports/member-directory", json={},
            headers={"Idempotency-Key": key},
        )
        self.assertEqual((missing.status_code, missing.json()["code"]), (428, "REAUTH_REQUIRED"))
        self.assertEqual(missing.json()["details"]["reauth"], {
            "actionCode": "platform.export.generate",
            "resourceType": "export_member_directory",
            "resourceId": "platform",
            "resourceVersion": None,
            "surface": "platform",
            "method": "POST",
            "path": "/platform/exports/member-directory",
        })
        proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.generate",
            "export_member_directory", "platform",
        )
        created = await self.platform.post(
            "/platform/exports/member-directory", json={},
            headers={"X-Reauth-Proof": proof, "Idempotency-Key": key},
        )
        self.assertEqual(created.status_code, 201, created.text)
        job = created.json()
        self.assertEqual(job["status"], "ready")
        replay = await self.platform.post(
            "/platform/exports/member-directory", json={},
            headers={"X-Reauth-Proof": proof, "Idempotency-Key": key},
        )
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertEqual(replay.json()["id"], job["id"])
        self.assertEqual(replay.json()["status"], "ready")
        listed = await self.platform.get("/platform/exports?page=1&pageSize=100")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertTrue(any(item["id"] == job["id"] for item in listed.json()["items"]))
        conflict_proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.generate",
            "export_audit_events", "platform",
        )
        conflict = await self.platform.post(
            "/platform/exports/audit-events", json={},
            headers={"X-Reauth-Proof": conflict_proof, "Idempotency-Key": key},
        )
        self.assertEqual((conflict.status_code, conflict.json()["code"]), (
            409, "IDEMPOTENCY_CONFLICT",
        ))
        download_proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.download",
            "export_job", job["id"],
        )
        downloaded = await self.platform.post(
            f'/platform/exports/{job["id"]}/download', json={},
            headers={"X-Reauth-Proof": download_proof},
        )
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertIn(b"\r\n", downloaded.content)
        text = downloaded.content.decode("utf-8")
        self.assertIn("'=SUM(1,1)", text)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0][0], "tenantCode")
        self.assertTrue(any("'=SUM(1,1)" in row for row in rows))
        second_proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.download",
            "export_job", job["id"],
        )
        second_download = await self.platform.post(
            f'/platform/exports/{job["id"]}/download', json={},
            headers={"X-Reauth-Proof": second_proof},
        )
        self.assertEqual((second_download.status_code, second_download.json()["code"]), (409, "EXPORT_NOT_DOWNLOADABLE"))

        audit_proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.generate",
            "export_audit_events", "platform",
        )
        audit_job = await self.platform.post(
            "/platform/exports/audit-events", json={},
            headers={"X-Reauth-Proof": audit_proof, "Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(audit_job.status_code, 201, audit_job.text)
        audit_id = audit_job.json()["id"]
        revoked = await self.platform.post(f"/platform/exports/{audit_id}/revoke", json={"reason": "撤权"})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        revoked_proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.download",
            "export_job", audit_id,
        )
        revoked_download = await self.platform.post(
            f"/platform/exports/{audit_id}/download", json={},
            headers={"X-Reauth-Proof": revoked_proof},
        )
        self.assertEqual((revoked_download.status_code, revoked_download.json()["code"]), (409, "EXPORT_REVOKED"))

        expire_proof = await self.reauth_proof(
            self.platform, "platform", "platform.export.generate",
            "export_audit_events", "platform",
        )
        expiring = await self.platform.post(
            "/platform/exports/audit-events", json={},
            headers={"X-Reauth-Proof": expire_proof, "Idempotency-Key": str(uuid4())},
        )
        expiring_id = expiring.json()["id"]
        with self.database.transaction() as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE export_jobs SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND WHERE id = %s",
                (expiring_id,),
            )
        expired = await self.platform.get(f"/platform/exports/{expiring_id}")
        self.assertEqual(expired.json()["status"], "expired")
        storage_files = list(Path(temp.name).glob("*.csv"))
        self.assertGreaterEqual(len(storage_files), 3)
        self.assertTrue(all(path.read_bytes() for path in storage_files))
        failures = self.all(
            "SELECT reason FROM audit_events WHERE action = 'platform.export.download' "
            "AND outcome = 'rejected' ORDER BY id",
        )
        reasons = {row["reason"] for row in failures}
        self.assertIn("EXPORT_NOT_DOWNLOADABLE", reasons)
        self.assertIn("EXPORT_REVOKED", reasons)
        generate_failure = self.one(
            "SELECT outcome, reason, target_type FROM audit_events "
            "WHERE action = 'platform.export.audit_events' ORDER BY id DESC LIMIT 1",
        )
        self.assertEqual(
            (generate_failure["outcome"], generate_failure["reason"], generate_failure["target_type"]),
            ("rejected", "IDEMPOTENCY_CONFLICT", "export_audit_events"),
        )

    async def test_tenant_export_only_contains_tenant_scope(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app.state.settings.export_dir = temp.name
        self.app.state.export_service._settings.export_dir = temp.name
        proof = await self.reauth_proof(
            self.tenant, "tenant", "tenant.export.generate",
            "export_audit_events", self.tenant_id,
        )
        created = await self.tenant.post(
            "/tenant/exports/audit-events", json={},
            headers={"X-Reauth-Proof": proof, "Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(created.status_code, 201, created.text)
        download_proof = await self.reauth_proof(
            self.tenant, "tenant", "tenant.export.download",
            "export_job", created.json()["id"],
        )
        downloaded = await self.tenant.post(
            f'/tenant/exports/{created.json()["id"]}/download', json={},
            headers={"X-Reauth-Proof": download_proof},
        )
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        text = downloaded.content.decode("utf-8")
        self.assertNotIn("test.platform.event", text)
