import csv
import hashlib
import io
import json
import os
import secrets
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.database import Database
from app.database.account_governance import AccountGovernanceRepository
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.models.security import ExportJob, ExportJobList
from app.services.access import (
    AccessError, now_utc, record_failure, scope_allows_tenant_global, utc,
)
from app.services.auth import AuthService
from app.services.reauth import ReauthService
from app.services.tenant_auth import TenantAuthService


EXPORT_TTL = timedelta(minutes=15)
PLATFORM_EXPORT = "platform.audit.export"
TENANT_EXPORT = "tenant.audit.export"
MEMBER_COLUMNS = (
    "tenantCode", "tenantName", "username", "displayName", "status", "roleCode",
    "roleName", "scopeType", "organizationName", "storeName", "departmentName",
    "validFrom", "validUntil", "grantStatus",
)
AUDIT_COLUMNS = (
    "id", "requestId", "tenantId", "actorType", "actorAccountId", "actorMemberId",
    "action", "targetType", "targetId", "outcome", "reason", "snapshotStatus",
    "policyVersion", "happenedAt",
)


class ExportService:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._settings = settings
        self._reauth = ReauthService(database)

    def generate_platform(
        self, kind: str, token: str | None, idempotency_key: str | None,
        proof: str | None, request_id: str, request_method: str, request_path: str,
    ) -> tuple[ExportJob, bool]:
        return self._generate(
            "platform", None, kind, token, idempotency_key, proof, request_id,
            request_method, request_path,
        )

    def generate_tenant(
        self, kind: str, token: str | None, idempotency_key: str | None,
        proof: str | None, request_id: str, request_method: str, request_path: str,
    ) -> tuple[ExportJob, bool]:
        return self._generate(
            "tenant", None, kind, token, idempotency_key, proof, request_id,
            request_method, request_path,
        )

    def job(self, job_id: str, scope_kind: str, token: str | None) -> ExportJob:
        with self._database.transaction() as connection:
            identity = self._identity(connection, scope_kind, token)
            row = self._job(connection, job_id, for_update=True)
            self._ensure_access(connection, identity, row)
            row = self._expire_if_needed(connection, row)
            return _job_view(row)

    def jobs(
        self, scope_kind: str, token: str | None, page: int, page_size: int,
    ) -> ExportJobList:
        with self._database.transaction() as connection:
            identity = self._identity(connection, scope_kind, token)
            conditions = ["scope_kind = %s", "creator_actor_type = %s"]
            parameters: list = [scope_kind, identity["actor_type"]]
            if identity["actor_type"] == "platform":
                conditions.append("creator_account_id = %s")
                parameters.append(identity["account_id"])
                conditions.append("tenant_id IS NULL")
            else:
                conditions.append("tenant_id = %s")
                parameters.append(identity["tenant_id"])
                conditions.append("creator_member_id = %s")
                parameters.append(identity["member_id"])
            where = " WHERE " + " AND ".join(conditions)
            total = self._one(
                connection, "SELECT COUNT(*) AS total FROM export_jobs" + where,
                tuple(parameters),
            )["total"]
            rows = self._all(
                connection,
                "SELECT id, kind, status, storage_name, sha256, row_count, download_count, "
                "max_downloads, expires_at, completed_at, downloaded_at, revoked_at, created_at, "
                "scope_kind, tenant_id, creator_actor_type, creator_account_id, creator_member_id "
                "FROM export_jobs" + where +
                " ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
                tuple(parameters + [page_size, (page - 1) * page_size]),
            )
            now = now_utc()
            for row in rows:
                if row["status"] in {"ready", "pending"} and row["expires_at"] <= now:
                    row["status"] = "expired"
            return ExportJobList(
                items=[_job_view(row) for row in rows], total=int(total),
                page=page, page_size=page_size,
            )

    def download(
        self, job_id: str, scope_kind: str, token: str | None, proof: str | None,
        request_id: str, request_method: str, request_path: str,
    ) -> tuple[bytes, str]:
        identity: dict | None = None
        try:
            with self._database.transaction() as connection:
                identity = self._identity(connection, scope_kind, token)
                row = self._job(connection, job_id, for_update=True)
                self._ensure_access(connection, identity, row)
                now = now_utc()
                row = self._expire_if_needed(connection, row, now)
                if row["status"] == "revoked":
                    raise AccessError(409, "EXPORT_REVOKED", "导出任务已撤销")
                if row["status"] == "expired":
                    raise AccessError(410, "EXPORT_EXPIRED", "导出任务已过期")
                if row["status"] != "ready" or int(row["download_count"]) >= int(row["max_downloads"]):
                    raise AccessError(409, "EXPORT_NOT_DOWNLOADABLE", "导出文件不可下载")
                self._reauth.consume(
                    connection, proof, actor_type=identity["actor_type"],
                    account_id=identity["account_id"], member_id=identity["member_id"],
                    tenant_id=identity["tenant_id"], session_id=identity["session_id"],
                    auth_epoch=identity["auth_epoch"],
                    action=f"{scope_kind}.export.download", resource_type="export_job",
                    resource_id=job_id, resource_version=None,
                    request_method=request_method, request_path=request_path,
                )
                path = self._path(row["storage_name"])
                data = path.read_bytes()
                if hashlib.sha256(data).digest() != row["sha256"]:
                    raise AccessError(500, "EXPORT_INTEGRITY_FAILED", "导出文件完整性校验失败")
                self._write(
                    connection,
                    "UPDATE export_jobs SET status = 'downloaded', download_count = 1, "
                    "downloaded_at = %s, updated_at = %s WHERE id = %s",
                    (now, now, job_id),
                )
                TenantAuthRepository(connection).audit(
                    request_id, identity["actor_type"], identity["member_id"], identity["account_id"],
                    identity["tenant_id"], f"{scope_kind}.export.download", "export_job", job_id,
                    "success", now, reason="EXPORT_DOWNLOADED", after={"downloadCount": 1},
                )
                return data, f"{row['kind']}-{job_id}.csv"
        except Exception as error:
            status = getattr(error, "status", None)
            reason = getattr(error, "code", None) or type(error).__name__
            record_failure(
                self._database, request_id=request_id,
                action=f"{scope_kind}.export.download", target_type="export_job",
                target_id=job_id,
                outcome=(
                    "denied" if status in {401, 403, 404}
                    else "failed" if status is None or status >= 500
                    else "rejected"
                ),
                reason=reason,
                tenant_id=identity["tenant_id"] if identity else None,
                actor_member_id=identity["member_id"] if identity else None,
                actor_account_id=identity["account_id"] if identity else None,
            )
            raise

    def revoke(
        self, job_id: str, scope_kind: str, token: str | None, reason: str,
        request_id: str,
    ) -> ExportJob:
        identity: dict | None = None
        try:
            with self._database.transaction() as connection:
                identity = self._identity(connection, scope_kind, token)
                row = self._job(connection, job_id, for_update=True)
                self._ensure_access(connection, identity, row)
                now = now_utc()
                self._write(
                    connection,
                    "UPDATE export_jobs SET status = 'revoked', revoked_at = %s, updated_at = %s WHERE id = %s",
                    (now, now, job_id),
                )
                TenantAuthRepository(connection).audit(
                    request_id, identity["actor_type"], identity["member_id"], identity["account_id"],
                    identity["tenant_id"], f"{scope_kind}.export.revoke", "export_job", job_id,
                    "success", now, reason=reason,
                )
                return _job_view(self._job(connection, job_id))
        except Exception as error:
            status = getattr(error, "status", None)
            error_code = getattr(error, "code", None) or type(error).__name__
            record_failure(
                self._database, request_id=request_id,
                action=f"{scope_kind}.export.revoke", target_type="export_job",
                target_id=job_id,
                outcome=(
                    "denied" if status in {401, 403, 404}
                    else "failed" if status is None or status >= 500
                    else "rejected"
                ),
                reason=error_code,
                tenant_id=identity["tenant_id"] if identity else None,
                actor_member_id=identity["member_id"] if identity else None,
                actor_account_id=identity["account_id"] if identity else None,
            )
            raise

    def _generate(
        self, scope_kind: str, tenant_id: str | None, kind: str, token: str | None,
        idempotency_key: str | None, proof: str | None, request_id: str,
        request_method: str, request_path: str,
    ) -> tuple[ExportJob, bool]:
        context: dict = {}
        try:
            return self._generate_inner(
                scope_kind, tenant_id, kind, token, idempotency_key, proof,
                request_id, request_method, request_path, context,
            )
        except Exception as error:
            status = getattr(error, "status", None)
            reason = getattr(error, "code", None) or type(error).__name__
            record_failure(
                self._database, request_id=request_id,
                action=f"{scope_kind}.export.{kind}",
                target_type=f"export_{kind}",
                target_id=context.get("tenant_id") or ("platform" if scope_kind == "platform" else context.get("actor_id") or "unknown"),
                outcome=(
                    "denied" if status in {401, 403, 404}
                    else "failed" if status is None or status >= 500
                    else "rejected"
                ),
                reason=reason,
                tenant_id=context.get("tenant_id"),
                actor_member_id=context.get("member_id"),
                actor_account_id=context.get("account_id"),
            )
            raise

    def _generate_inner(
        self, scope_kind: str, tenant_id: str | None, kind: str, token: str | None,
        idempotency_key: str | None, proof: str | None, request_id: str,
        request_method: str, request_path: str, failure_context: dict,
    ) -> tuple[ExportJob, bool]:
        if kind not in {"member_directory", "audit_events"}:
            raise AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
        if not idempotency_key:
            raise AccessError(428, "IDEMPOTENCY_REQUIRED", "写操作必须提供 Idempotency-Key")
        digest = _digest({"scope": scope_kind, "kind": kind})
        record = None
        with self._database.transaction() as connection:
            identity = self._identity(connection, scope_kind, token)
            failure_context.update({
                "account_id": identity["account_id"],
                "member_id": identity["member_id"],
                "tenant_id": identity["tenant_id"],
                "actor_id": identity["account_id"] or identity["member_id"],
            })
            tenant_id = identity["tenant_id"]
            operation = f"{scope_kind}.export.{kind}"
            if scope_kind == "platform":
                idem = AccountGovernanceRepository(connection)
                record = idem.begin_idempotency(
                    str(uuid4()), identity["account_id"], idempotency_key,
                    operation, digest, now_utc(),
                )
            else:
                idem = TenantOperationsRepository(connection)
                record = idem.begin_idempotency(
                    str(uuid4()), tenant_id, identity["actor_type"], identity["member_id"],
                    identity["account_id"], idempotency_key, operation, digest, now_utc(),
                )
            if record["status"] == "completed":
                if record["operation"] != operation or record["request_digest"] != digest:
                    raise AccessError(409, "IDEMPOTENCY_CONFLICT", "IDEMPOTENCY_CONFLICT")
                body = record["response_body"]
                return ExportJob.model_validate(json.loads(body) if isinstance(body, str) else body), True
            if not record.get("created"):
                raise AccessError(409, "IDEMPOTENCY_IN_PROGRESS", "相同幂等键的请求正在处理中")
            failure_context["idempotency_record_id"] = record["id"]
            now = now_utc()
            self._reauth.consume(
                connection, proof, actor_type=identity["actor_type"],
                account_id=identity["account_id"], member_id=identity["member_id"],
                tenant_id=tenant_id, session_id=identity["session_id"],
                auth_epoch=identity["auth_epoch"],
                action=f"{scope_kind}.export.generate",
                resource_type=f"export_{kind}",
                resource_id=tenant_id or "platform", resource_version=None,
                request_method=request_method, request_path=request_path,
            )
            job_id = str(uuid4())
            self._write(
                connection,
                "INSERT INTO export_jobs "
                "(id, scope_kind, tenant_id, creator_actor_type, creator_account_id, "
                "creator_member_id, kind, status, download_count, max_downloads, expires_at, "
                "created_at, updated_at) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, 'pending', 0, 1, %s, %s, %s)",
                (job_id, scope_kind, tenant_id, identity["actor_type"],
                 identity["account_id"], identity["member_id"], kind,
                 now + EXPORT_TTL, now, now),
            )
            TenantAuthRepository(connection).audit(
                request_id, identity["actor_type"], identity["member_id"], identity["account_id"],
                tenant_id, f"{scope_kind}.export.generate", "export_job", job_id,
                "success", now, reason="EXPORT_CREATED",
            )
        try:
            rows, headers = self._rows(scope_kind, tenant_id, kind)
            data = _csv_bytes(headers, rows)
            storage_name = f"{job_id}-{secrets.token_hex(8)}.csv"
            path = self._path(storage_name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            with self._database.transaction() as connection:
                self._write(
                    connection,
                    "UPDATE export_jobs SET status = 'ready', storage_name = %s, sha256 = %s, "
                    "row_count = %s, completed_at = %s, updated_at = %s WHERE id = %s",
                    (storage_name, hashlib.sha256(data).digest(), len(rows),
                     now_utc(), now_utc(), job_id),
                )
                row = self._job(connection, job_id)
                ready_job = _job_view(row)
                ready_body = ready_job.model_dump(mode="json", by_alias=True)
                if scope_kind == "platform":
                    AccountGovernanceRepository(connection).complete_idempotency(
                        record["id"], 201, ready_body, now_utc(),
                    )
                else:
                    TenantOperationsRepository(connection).complete_idempotency(
                        record["id"], 201, ready_body, now_utc(),
                    )
                return ready_job, False
        except Exception as error:
            with self._database.transaction() as connection:
                self._write(
                    connection,
                    "UPDATE export_jobs SET status = 'failed', last_error = %s, updated_at = %s WHERE id = %s",
                    (type(error).__name__, now_utc(), job_id),
                )
                table = (
                    "platform_idempotency_records"
                    if scope_kind == "platform" else "tenant_idempotency_keys"
                )
                self._write(
                    connection,
                    f"DELETE FROM {table} WHERE id = %s AND status = 'processing'",
                    (record["id"],),
                )
            if "storage_name" in locals():
                try:
                    self._path(storage_name).unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def _identity(self, connection, scope_kind: str, token: str | None) -> dict:
        now = now_utc()
        if scope_kind == "platform":
            account, session_id, now = AuthService.require_session(AuthRepository(connection), token)
            actions = PermissionRepository(connection).global_actions(account["id"], now)
            if PLATFORM_EXPORT not in actions:
                raise _not_found()
            return {
                "actor_type": "platform", "account_id": account["id"], "member_id": None,
                "tenant_id": None, "session_id": session_id,
                "auth_epoch": int(account["auth_epoch"]),
            }
        context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
        if TENANT_EXPORT not in context.actions or not scope_allows_tenant_global(context):
            raise _not_found()
        member = TenantAuthRepository(connection).find_session_member(
            context.tenant_id, context.member_id,
        )
        return {
            "actor_type": "tenant", "account_id": None, "member_id": context.member_id,
            "tenant_id": context.tenant_id, "session_id": context.session_id or "",
            "auth_epoch": int(member["auth_epoch"]),
        }

    def _ensure_access(self, connection, identity: dict, row: dict) -> None:
        if row is None:
            raise _not_found()
        if identity["actor_type"] == "platform":
            if row["scope_kind"] != "platform":
                raise _not_found()
        else:
            if row["scope_kind"] != "tenant" or row["tenant_id"] != identity["tenant_id"]:
                raise _not_found()
        if row["creator_actor_type"] != identity["actor_type"]:
            raise _not_found()
        if identity["actor_type"] == "platform" and row["creator_account_id"] != identity["account_id"]:
            raise _not_found()
        if identity["actor_type"] == "tenant" and row["creator_member_id"] != identity["member_id"]:
            raise _not_found()

    def _rows(self, scope_kind: str, tenant_id: str | None, kind: str):
        with self._database.transaction() as connection:
            if kind == "member_directory":
                conditions = ["tenant.status IN ('trial','active','restricted')"]
                parameters = []
                if scope_kind == "tenant":
                    conditions.append("tenant.id = %s")
                    parameters.append(tenant_id)
                rows = self._all(
                    connection,
                    "SELECT tenant.code AS tenantCode, tenant.name AS tenantName, member.username, "
                    "member.display_name AS displayName, member.status, role.code AS roleCode, "
                    "role.name AS roleName, grant_row.scope_type AS scopeType, "
                    "organization.name AS organizationName, store_row.name AS storeName, "
                    "department.name AS departmentName, grant_row.valid_from AS validFrom, "
                    "grant_row.valid_until AS validUntil, grant_row.status AS grantStatus "
                    "FROM tenant_members AS member JOIN tenants AS tenant ON tenant.id = member.tenant_id "
                    "JOIN tenant_member_grants AS grant_row ON grant_row.tenant_id = member.tenant_id "
                    "AND grant_row.member_id = member.id JOIN tenant_roles AS role "
                    "ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id "
                    "LEFT JOIN tenant_organizations AS organization ON organization.tenant_id = tenant.id "
                    "AND organization.id = grant_row.scope_organization_id "
                    "LEFT JOIN tenant_stores AS store_row ON store_row.tenant_id = grant_row.tenant_id "
                    "AND store_row.organization_id = grant_row.scope_organization_id "
                    "AND store_row.id = grant_row.scope_store_id "
                    "LEFT JOIN tenant_departments AS department ON department.tenant_id = grant_row.tenant_id "
                    "AND department.organization_id = grant_row.scope_organization_id "
                    "AND department.id = grant_row.scope_department_id WHERE " + " AND ".join(conditions) +
                    " ORDER BY tenant.code, member.username, role.code LIMIT 10000",
                    tuple(parameters),
                )
                return rows, MEMBER_COLUMNS
            conditions = ["1 = 1"]
            parameters = []
            if scope_kind == "tenant":
                conditions.append("tenant_id = %s")
                parameters.append(tenant_id)
            rows = self._all(
                connection,
                "SELECT id, request_id AS requestId, tenant_id AS tenantId, actor_type AS actorType, "
                "actor_account_id AS actorAccountId, actor_member_id AS actorMemberId, action, "
                "target_type AS targetType, target_id AS targetId, outcome, reason, "
                "snapshot_status AS snapshotStatus, policy_version AS policyVersion, "
                "happened_at AS happenedAt FROM audit_events WHERE " + " AND ".join(conditions) +
                " ORDER BY happened_at DESC, id DESC LIMIT 10000",
                tuple(parameters),
            )
            return rows, AUDIT_COLUMNS

    def _job(self, connection, job_id: str, *, for_update: bool = False) -> dict | None:
        return self._one(
            connection,
            "SELECT id, kind, status, storage_name, sha256, row_count, download_count, "
            "max_downloads, expires_at, completed_at, downloaded_at, revoked_at, created_at, "
            "scope_kind, tenant_id, creator_actor_type, creator_account_id, creator_member_id "
            "FROM export_jobs WHERE id = %s" + (" FOR UPDATE" if for_update else ""),
            (job_id,),
        )

    def _expire_if_needed(self, connection, row: dict, now=None) -> dict:
        now = now or now_utc()
        if row["status"] in {"ready", "pending"} and row["expires_at"] <= now:
            self._write(
                connection,
                "UPDATE export_jobs SET status = 'expired', updated_at = %s WHERE id = %s",
                (now, row["id"]),
            )
            row["status"] = "expired"
        return row

    def _path(self, storage_name: str) -> Path:
        if not self._settings.export_dir:
            raise AccessError(503, "EXPORT_UNAVAILABLE", "导出目录未配置")
        root = Path(self._settings.export_dir).resolve()
        target = (root / storage_name).resolve()
        if root not in target.parents:
            raise AccessError(500, "EXPORT_PATH_INVALID", "导出文件路径无效")
        return target

    @staticmethod
    def _one(connection, sql: str, parameters: tuple) -> dict | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    @staticmethod
    def _all(connection, sql: str, parameters: tuple) -> list[dict]:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return list(cursor.fetchall())

    @staticmethod
    def _write(connection, sql: str, parameters: tuple) -> None:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)


def _job_view(row: dict) -> ExportJob:
    return ExportJob(
        id=row["id"], kind=row["kind"], status=row["status"], row_count=int(row["row_count"]),
        download_count=int(row["download_count"]), max_downloads=int(row["max_downloads"]),
        sha256=row["sha256"].hex() if row["sha256"] else None,
        expires_at=utc(row["expires_at"]), completed_at=utc(row["completed_at"]),
        downloaded_at=utc(row["downloaded_at"]), revoked_at=utc(row["revoked_at"]),
        created_at=utc(row["created_at"]),
    )


def _csv_bytes(headers: tuple[str, ...], rows: list[dict]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe_csv(row.get(header)) for header in headers])
    return output.getvalue().encode("utf-8")


def _safe_csv(value) -> str:
    if value is None:
        return ""
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _digest(value: dict) -> bytes:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).digest()


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
