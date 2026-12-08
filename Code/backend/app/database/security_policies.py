from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from pymysql.connections import Connection


DEFAULT_IDLE_MINUTES = 30
DEFAULT_ABSOLUTE_MINUTES = 480
DEFAULT_ABNORMAL_THRESHOLD = 5
DEFAULT_ABNORMAL_WINDOW_MINUTES = 15
DEFAULT_LOCKOUT_MINUTES = 15
DEFAULT_REAUTH_TTL_SECONDS = 300
DEFAULT_RECOVERY_TTL_SECONDS = 900
DEFAULT_REAUTH_MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class EffectivePolicy:
    id: str
    scope_kind: str
    tenant_id: str | None
    idle_timeout_minutes: int
    absolute_timeout_minutes: int
    abnormal_threshold: int
    abnormal_window_minutes: int
    lockout_minutes: int
    admin_review_mode: str
    reauth_method: str
    reauth_ttl_seconds: int
    recovery_ttl_seconds: int
    reauth_max_attempts: int
    recovery_enabled: bool
    version: int
    updated_by: str | None
    updated_at: datetime


_POLICY_COLUMNS = (
    "id, scope_kind, tenant_id, idle_timeout_minutes, absolute_timeout_minutes, "
    "abnormal_threshold, abnormal_window_minutes, lockout_minutes, admin_review_mode, "
    "reauth_method, reauth_ttl_seconds, recovery_ttl_seconds, reauth_max_attempts, "
    "recovery_enabled, version, updated_by, updated_at"
)


class SecurityPolicyRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def platform_policy(self, *, for_update: bool = False) -> EffectivePolicy:
        row = self._one(
            f"SELECT {_POLICY_COLUMNS} FROM security_policies "
            "WHERE scope_kind = 'platform' LIMIT 1" + (" FOR UPDATE" if for_update else ""),
            (),
        )
        if row is None:
            raise RuntimeError("平台安全策略缺失")
        return EffectivePolicy(**row)

    def tenant_policy(self, tenant_id: str, *, for_update: bool = False) -> EffectivePolicy:
        row = self._one(
            f"SELECT {_POLICY_COLUMNS} FROM security_policies "
            "WHERE scope_kind = 'tenant' AND tenant_id = %s"
            + (" FOR UPDATE" if for_update else ""),
            (tenant_id,),
        )
        if row is None:
            self.ensure_tenant_policy(tenant_id, None, datetime.utcnow())
            row = self._one(
                f"SELECT {_POLICY_COLUMNS} FROM security_policies "
                "WHERE scope_kind = 'tenant' AND tenant_id = %s",
                (tenant_id,),
            )
        if row is None:
            raise RuntimeError("租户安全策略缺失")
        return EffectivePolicy(**row)

    def tenant_policy_for_code(self, tenant_code: str) -> EffectivePolicy:
        row = self._one(
            "SELECT id FROM tenants WHERE normalized_code = %s", (tenant_code,),
        )
        return self.tenant_policy(row["id"]) if row else self.default_tenant_policy()

    def default_tenant_policy(self) -> EffectivePolicy:
        return EffectivePolicy(
            "default-tenant", "tenant", None, DEFAULT_IDLE_MINUTES, DEFAULT_ABSOLUTE_MINUTES,
            DEFAULT_ABNORMAL_THRESHOLD, DEFAULT_ABNORMAL_WINDOW_MINUTES, DEFAULT_LOCKOUT_MINUTES,
            "off", "password", DEFAULT_REAUTH_TTL_SECONDS, DEFAULT_RECOVERY_TTL_SECONDS,
            DEFAULT_REAUTH_MAX_ATTEMPTS, True, 1, None, datetime.utcnow(),
        )

    def ensure_tenant_policy(
        self, tenant_id: str, updated_by: str | None, now: datetime,
    ) -> None:
        self._write(
            "INSERT INTO security_policies "
            "(id, scope_kind, tenant_id, idle_timeout_minutes, absolute_timeout_minutes, "
            "abnormal_threshold, abnormal_window_minutes, lockout_minutes, admin_review_mode, "
            "reauth_method, reauth_ttl_seconds, recovery_ttl_seconds, reauth_max_attempts, "
            "recovery_enabled, version, updated_by, updated_at) "
            "VALUES (%s, 'tenant', %s, %s, %s, %s, %s, %s, 'off', 'password', %s, %s, %s, TRUE, 1, %s, %s) "
            "ON DUPLICATE KEY UPDATE id = id",
            (str(uuid4()), tenant_id, DEFAULT_IDLE_MINUTES, DEFAULT_ABSOLUTE_MINUTES,
             DEFAULT_ABNORMAL_THRESHOLD, DEFAULT_ABNORMAL_WINDOW_MINUTES, DEFAULT_LOCKOUT_MINUTES,
             DEFAULT_REAUTH_TTL_SECONDS, DEFAULT_RECOVERY_TTL_SECONDS,
             DEFAULT_REAUTH_MAX_ATTEMPTS, updated_by, now),
        )

    def update_policy(
        self, policy_id: str, values: dict, actor_id: str | None, now: datetime,
    ) -> None:
        self._write(
            "UPDATE security_policies SET idle_timeout_minutes = %s, absolute_timeout_minutes = %s, "
            "abnormal_threshold = %s, abnormal_window_minutes = %s, lockout_minutes = %s, "
            "admin_review_mode = %s, reauth_method = %s, reauth_ttl_seconds = %s, "
            "recovery_ttl_seconds = %s, reauth_max_attempts = %s, recovery_enabled = %s, "
            "version = version + 1, updated_by = %s, updated_at = %s WHERE id = %s",
            (values["idle_timeout_minutes"], values["absolute_timeout_minutes"],
             values["abnormal_threshold"], values["abnormal_window_minutes"],
             values["lockout_minutes"], values["admin_review_mode"], values["reauth_method"],
             values["reauth_ttl_seconds"], values["recovery_ttl_seconds"],
             values["reauth_max_attempts"], values["recovery_enabled"], actor_id, now, policy_id),
        )

    def policy_version(self, scope_kind: str, tenant_id: str | None) -> int:
        return (
            self.platform_policy() if scope_kind == "platform"
            else self.tenant_policy(str(tenant_id))
        ).version

    def _one(self, sql: str, parameters: tuple) -> dict | None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchone()

    def _write(self, sql: str, parameters: tuple) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)