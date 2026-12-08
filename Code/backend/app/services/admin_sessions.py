from datetime import timedelta

from app.database import Database
from app.database.auth import AuthRepository
from app.database.permissions import PermissionRepository
from app.database.security_policies import SecurityPolicyRepository
from app.database.tenant_auth import TenantAuthRepository
from app.models.security import AdminSession, AdminSessionList, AdminSessionRevoke, RevokedCount
from app.services.access import (
    AccessError, now_utc, record_failure, require_action, scope_allows_department_manage,
    scope_allows_organization_manage, scope_allows_store_manage, scope_allows_tenant_global, utc,
)
from app.services.actors import resolve_platform_actor
from app.services.auth import AuthService
from app.services.reauth import ReauthService
from app.services.tenant_auth import TenantAuthService


PLATFORM_ACTION = "platform.session.manage"
TENANT_ACTION = "tenant.session.manage"


class AdminSessionService:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._reauth = ReauthService(database)

    def platform_account_sessions(self, account_id: str, token: str | None) -> AdminSessionList:
        with self._database.transaction() as connection:
            actor, current_session, now = self._platform_global_actor(connection, token)
            target = self._one(connection, "SELECT id FROM platform_accounts WHERE id = %s", (account_id,))
            if target is None:
                raise _not_found()
            policy = SecurityPolicyRepository(connection).platform_policy()
            return AdminSessionList(items=self._platform_sessions(
                connection, account_id, policy, now, current_session,
            ))

    def platform_member_sessions(
        self, tenant_id: str, member_id: str, token: str | None,
    ) -> AdminSessionList:
        with self._database.transaction() as connection:
            actor = resolve_platform_actor(connection, token, tenant_id)
            require_action(actor, TENANT_ACTION)
            member = self._member(connection, tenant_id, member_id)
            if member is None or not self._member_visible(connection, actor, tenant_id, member_id):
                raise _not_found()
            policy = SecurityPolicyRepository(connection).tenant_policy(tenant_id)
            return AdminSessionList(items=self._tenant_sessions(
                connection, tenant_id, member_id, policy, now_utc(), actor.session_id,
            ))

    def tenant_member_sessions(self, member_id: str, token: str | None) -> AdminSessionList:
        with self._database.transaction() as connection:
            context = TenantAuthService.require_session(TenantAuthRepository(connection), token)
            require_action(context, TENANT_ACTION)
            member = self._member(connection, context.tenant_id, member_id)
            if member is None or not self._tenant_member_visible(connection, context, member_id):
                raise _not_found()
            policy = SecurityPolicyRepository(connection).tenant_policy(context.tenant_id)
            return AdminSessionList(items=self._tenant_sessions(
                connection, context.tenant_id, member_id, policy, now_utc(), context.session_id,
            ))

    def revoke_platform_sessions(
        self, account_id: str, token: str | None, data: AdminSessionRevoke,
        proof: str | None, request_id: str, request_method: str, request_path: str,
    ) -> RevokedCount:
        actor = None
        try:
            with self._database.transaction() as connection:
                account, current_session, now = self._platform_global_actor(connection, token)
                actor = account
                target = self._one(connection, "SELECT id, auth_epoch FROM platform_accounts WHERE id = %s FOR UPDATE", (account_id,))
                if target is None:
                    raise _not_found()
                if data.session_id is not None:
                    session = self._one(
                        connection,
                        "SELECT id FROM platform_sessions WHERE account_id = %s AND id = %s FOR UPDATE",
                        (account_id, str(data.session_id)),
                    )
                    if session is None:
                        raise _not_found()
                self._reauth.consume(
                    connection, proof, actor_type="platform", account_id=account["id"], member_id=None,
                    tenant_id=None, session_id=current_session, auth_epoch=int(account["auth_epoch"]),
                    action="platform.session.revoke", resource_type="account_sessions",
                    resource_id=account_id, resource_version=None,
                    request_method=request_method, request_path=request_path,
                )
                count = self._revoke_platform(
                    connection, account_id, str(data.session_id) if data.session_id else None, now,
                )
                TenantAuthRepository(connection).audit(
                    request_id, "platform", None, account["id"], None,
                    "platform.session.revoke", "account_sessions", account_id,
                    "success", now, reason=data.reason, after={"revokedCount": count},
                )
                return RevokedCount(revoked_count=count)
        except AccessError as error:
            if actor is not None:
                record_failure(
                    self._database, request_id=request_id, action="platform.session.revoke",
                    target_type="account_sessions", target_id=account_id,
                    outcome="rejected", reason=error.code, actor_account_id=actor["id"],
                )
            raise

    def revoke_platform_member_sessions(
        self, tenant_id: str, member_id: str, token: str | None, data: AdminSessionRevoke,
        proof: str | None, request_id: str, request_method: str, request_path: str,
    ) -> RevokedCount:
        account: dict | None = None
        try:
            with self._database.transaction() as connection:
                account, _, _ = AuthService.require_session(
                    AuthRepository(connection), token,
                )
                actor = resolve_platform_actor(connection, token, tenant_id)
                require_action(actor, TENANT_ACTION)
                if (
                    self._member(connection, tenant_id, member_id) is None
                    or not self._member_visible(connection, actor, tenant_id, member_id)
                ):
                    raise _not_found()
                if data.session_id is not None and self._tenant_session(
                    connection, tenant_id, member_id, str(data.session_id),
                ) is None:
                    raise _not_found()
                self._reauth.consume(
                    connection, proof, actor_type="platform", account_id=actor.account_id,
                    member_id=None, tenant_id=tenant_id, session_id=actor.session_id or "",
                    auth_epoch=int(account["auth_epoch"]), action="tenant.session.revoke",
                    resource_type="member_sessions", resource_id=member_id, resource_version=None,
                    request_method=request_method, request_path=request_path,
                )
                now = now_utc()
                count = self._revoke_tenant(
                    connection, tenant_id, member_id,
                    str(data.session_id) if data.session_id else None, now,
                )
                TenantAuthRepository(connection).audit(
                    request_id, "platform", None, actor.account_id, tenant_id,
                    "tenant.session.revoke", "member_sessions", member_id,
                    "success", now, reason=data.reason, after={"revokedCount": count},
                )
                return RevokedCount(revoked_count=count)
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action="tenant.session.revoke",
                target_type="member_sessions", target_id=member_id,
                outcome="denied" if error.status in {401, 403, 404} else "rejected",
                reason=error.code, tenant_id=tenant_id,
                actor_account_id=account["id"] if account else None,
            )
            raise

    def revoke_tenant_member_sessions(
        self, member_id: str, token: str | None, data: AdminSessionRevoke,
        proof: str | None, request_id: str, request_method: str, request_path: str,
    ) -> RevokedCount:
        context = None
        try:
            with self._database.transaction() as connection:
                context = TenantAuthService.require_session(
                    TenantAuthRepository(connection), token,
                )
                require_action(context, TENANT_ACTION)
                if (
                    self._member(connection, context.tenant_id, member_id) is None
                    or not self._tenant_member_visible(connection, context, member_id)
                ):
                    raise _not_found()
                if data.session_id is not None and self._tenant_session(
                    connection, context.tenant_id, member_id, str(data.session_id),
                ) is None:
                    raise _not_found()
                member = self._one(
                    connection,
                    "SELECT auth_epoch FROM tenant_members WHERE tenant_id = %s AND id = %s",
                    (context.tenant_id, context.member_id),
                )
                self._reauth.consume(
                    connection, proof, actor_type="tenant", account_id=None,
                    member_id=context.member_id, tenant_id=context.tenant_id,
                    session_id=context.session_id or "", auth_epoch=int(member["auth_epoch"]),
                    action="tenant.session.revoke", resource_type="member_sessions",
                    resource_id=member_id, resource_version=None,
                    request_method=request_method, request_path=request_path,
                )
                now = now_utc()
                count = self._revoke_tenant(
                    connection, context.tenant_id, member_id,
                    str(data.session_id) if data.session_id else None, now,
                )
                TenantAuthRepository(connection).audit(
                    request_id, "tenant", context.member_id, None, context.tenant_id,
                    "tenant.session.revoke", "member_sessions", member_id,
                    "success", now, reason=data.reason, after={"revokedCount": count},
                )
                return RevokedCount(revoked_count=count)
        except AccessError as error:
            record_failure(
                self._database, request_id=request_id, action="tenant.session.revoke",
                target_type="member_sessions", target_id=member_id,
                outcome="denied" if error.status in {401, 403, 404} else "rejected",
                reason=error.code, tenant_id=context.tenant_id if context else None,
                actor_member_id=context.member_id if context else None,
            )
            raise

    def _platform_global_actor(self, connection, token: str | None):
        account, session_id, now = AuthService.require_session(AuthRepository(connection), token)
        actions = PermissionRepository(connection).global_actions(account["id"], now)
        if PLATFORM_ACTION not in actions:
            raise _not_found()
        return account, session_id, now

    def _platform_sessions(self, connection, account_id: str, policy, now, current: str | None):
        rows = self._all(
            connection,
            "SELECT id, created_at, last_seen_at, expires_at, user_agent FROM platform_sessions "
            "WHERE account_id = %s AND revoked_at IS NULL ORDER BY created_at DESC, id DESC",
            (account_id,),
        )
        absolute = timedelta(minutes=policy.absolute_timeout_minutes)
        idle = timedelta(minutes=policy.idle_timeout_minutes)
        return [
            AdminSession(
                id=row["id"], account_id=account_id, created_at=utc(row["created_at"]),
                last_seen_at=utc(row["last_seen_at"]), expires_at=utc(min(row["expires_at"], row["created_at"] + absolute)),
                user_agent=row["user_agent"], current=row["id"] == current,
            )
            for row in rows
            if row["created_at"] + absolute > now and row["last_seen_at"] > now - idle
        ]

    def _tenant_sessions(self, connection, tenant_id: str, member_id: str, policy, now, current: str | None):
        rows = self._all(
            connection,
            "SELECT id, created_at, last_seen_at, expires_at, user_agent FROM tenant_sessions "
            "WHERE tenant_id = %s AND member_id = %s AND revoked_at IS NULL "
            "ORDER BY created_at DESC, id DESC",
            (tenant_id, member_id),
        )
        absolute = timedelta(minutes=policy.absolute_timeout_minutes)
        idle = timedelta(minutes=policy.idle_timeout_minutes)
        return [
            AdminSession(
                id=row["id"], member_id=member_id, tenant_id=tenant_id,
                created_at=utc(row["created_at"]), last_seen_at=utc(row["last_seen_at"]),
                expires_at=utc(min(row["expires_at"], row["created_at"] + absolute)),
                user_agent=row["user_agent"], current=row["id"] == current,
            )
            for row in rows
            if row["created_at"] + absolute > now and row["last_seen_at"] > now - idle
        ]

    def _revoke_platform(self, connection, account_id: str, session_id: str | None, now) -> int:
        if session_id:
            sql = "UPDATE platform_sessions SET revoked_at = %s WHERE account_id = %s AND id = %s AND revoked_at IS NULL"
            return self._write_count(connection, sql, (now, account_id, session_id))
        sql = "UPDATE platform_sessions SET revoked_at = %s WHERE account_id = %s AND revoked_at IS NULL"
        return self._write_count(connection, sql, (now, account_id))

    def _revoke_tenant(self, connection, tenant_id: str, member_id: str, session_id: str | None, now) -> int:
        if session_id:
            sql = ("UPDATE tenant_sessions SET revoked_at = %s WHERE tenant_id = %s AND member_id = %s "
                   "AND id = %s AND revoked_at IS NULL")
            return self._write_count(connection, sql, (now, tenant_id, member_id, session_id))
        sql = ("UPDATE tenant_sessions SET revoked_at = %s WHERE tenant_id = %s AND member_id = %s "
               "AND revoked_at IS NULL")
        return self._write_count(connection, sql, (now, tenant_id, member_id))

    def _member(self, connection, tenant_id: str, member_id: str) -> dict | None:
        return self._one(
            connection,
            "SELECT id FROM tenant_members WHERE tenant_id = %s AND id = %s",
            (tenant_id, member_id),
        )

    def _tenant_session(
        self, connection, tenant_id: str, member_id: str, session_id: str,
    ) -> dict | None:
        return self._one(
            connection,
            "SELECT id FROM tenant_sessions WHERE tenant_id = %s AND member_id = %s AND id = %s",
            (tenant_id, member_id, session_id),
        )

    def _member_visible(self, connection, actor, tenant_id: str, member_id: str) -> bool:
        if scope_allows_tenant_global(actor):
            return True
        rows = self._all(connection, "SELECT scope_type, scope_organization_id, scope_store_id, scope_department_id FROM tenant_member_grants WHERE tenant_id = %s AND member_id = %s AND status = 'active' AND valid_from <= UTC_TIMESTAMP(6) AND valid_until > UTC_TIMESTAMP(6)", (tenant_id, member_id))
        return self._scopes_visible(actor, rows)

    def _tenant_member_visible(self, connection, actor, member_id: str) -> bool:
        if actor.member_id == member_id or scope_allows_tenant_global(actor):
            return True
        rows = self._all(connection, "SELECT scope_type, scope_organization_id, scope_store_id, scope_department_id FROM tenant_member_grants WHERE tenant_id = %s AND member_id = %s AND status = 'active' AND valid_from <= UTC_TIMESTAMP(6) AND valid_until > UTC_TIMESTAMP(6)", (actor.tenant_id, member_id))
        return self._scopes_visible(actor, rows)

    @staticmethod
    def _scopes_visible(actor, rows) -> bool:
        for row in rows:
            if row["scope_type"] == "department" and scope_allows_department_manage(actor, row["scope_organization_id"], row["scope_store_id"], row["scope_department_id"]):
                return True
            if row["scope_type"] == "store" and scope_allows_store_manage(actor, row["scope_organization_id"], row["scope_store_id"]):
                return True
            if row["scope_type"] == "organization" and scope_allows_organization_manage(actor, row["scope_organization_id"]):
                return True
        return False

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
    def _write_count(connection, sql: str, parameters: tuple) -> int:
        with connection.cursor() as cursor:
            return cursor.execute(sql, parameters)


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
