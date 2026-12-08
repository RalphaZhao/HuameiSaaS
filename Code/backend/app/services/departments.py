import pymysql
from uuid import uuid4

from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.models.access import (
    DepartmentCreate, DepartmentList, DepartmentUpdate, DepartmentView, EntityStatusChange,
    OrganizationView, StoreView,
)
from app.services.access import (
    AccessError, ActorContext, audit_success, now_utc, record_failure, require_action,
    scope_allows_department, scope_allows_department_manage, scope_allows_organization,
)
from app.services.actors import resolve_platform_actor, resolve_tenant_actor
from app.services.tenancy_rules import TENANT_DEPARTMENT_MANAGE, TENANT_DEPARTMENT_READ, normalize_code


class DepartmentService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_departments(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        query: str, status: str | None, page: int, page_size: int,
    ) -> DepartmentList:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_DEPARTMENT_READ)
            rows = TenantOperationsRepository(connection).list_departments(tenant_id, query, status)
            allowed = [
                row for row in rows
                if scope_allows_department(actor, row["organization_id"], row["store_id"], row["id"])
            ]
            items = [_department(row, connection, tenant_id) for row in _page(allowed, page, page_size)]
            return DepartmentList(items=items, total=len(allowed), page=page, page_size=page_size)

    def department_detail(
        self, tenant_id: str, department_id: str, token: str | None, *, platform: bool, request_id: str,
    ) -> DepartmentView:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_DEPARTMENT_READ)
            row = TenantOperationsRepository(connection).find_department(tenant_id, department_id)
            if row is None or not scope_allows_department(
                actor, row["organization_id"], row["store_id"], department_id,
            ):
                raise _not_found()
            return _department(row, connection, tenant_id)

    def create_department(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        data: DepartmentCreate,
    ) -> DepartmentView:
        actor = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_DEPARTMENT_MANAGE)
                repository = TenantOperationsRepository(connection)
                target_store_id = str(data.store_id) if data.store_id else None
                if not repository.scope_chain_valid(
                    tenant_id, str(data.organization_id), target_store_id, None,
                ) or not scope_allows_department_manage(
                    actor, str(data.organization_id), target_store_id, "",
                ):
                    raise _not_found()
                department_id = str(uuid4())
                code = normalize_code(data.code)
                now = now_utc()
                repository.create_department(
                    department_id, tenant_id, str(data.organization_id),
                    str(data.store_id) if data.store_id else None,
                    code, code, data.name.strip(), data.scope, now,
                )
                row = repository.find_department(tenant_id, department_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_DEPARTMENT_MANAGE,
                    target_type="tenant_department", target_id=department_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    after=_department_data(row, connection, tenant_id),
                )
                return _department(row, connection, tenant_id)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_DEPARTMENT_MANAGE,
                    target_type="tenant_department", target_id=str(data.organization_id), outcome="denied",
                    reason=error.code, tenant_id=None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_DEPARTMENT_MANAGE,
                    target_type="tenant_department", target_id=str(data.organization_id), outcome="failed",
                    reason="DEPARTMENT_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "DEPARTMENT_CONFLICT", "部门编码已存在") from None
            raise

    def update_department(
        self, tenant_id: str, department_id: str, token: str | None, *, platform: bool,
        request_id: str, data: DepartmentUpdate,
    ) -> DepartmentView:
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_DEPARTMENT_MANAGE)
                repository = TenantOperationsRepository(connection)
                row = repository.find_department(tenant_id, department_id, for_update=True)
                if row is None or not scope_allows_department_manage(
                    actor, row["organization_id"], row["store_id"], department_id,
                ):
                    raise _not_found()
                target_store_id = str(data.store_id) if data.store_id else None
                if not repository.scope_chain_valid(
                    tenant_id, str(data.organization_id), target_store_id, department_id,
                ) or not scope_allows_department_manage(
                    actor, str(data.organization_id), target_store_id, department_id,
                ):
                    raise _not_found()
                before = _department_data(row, connection, tenant_id)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "部门资料已被更新")
                code = normalize_code(data.code)
                now = now_utc()
                repository.update_department(
                    tenant_id, department_id, str(data.organization_id),
                    str(data.store_id) if data.store_id else None,
                    code, code, data.name.strip(), data.scope, now,
                )
                updated = repository.find_department(tenant_id, department_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_DEPARTMENT_MANAGE,
                    target_type="tenant_department", target_id=department_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    before=before, after=_department_data(updated, connection, tenant_id),
                )
                return _department(updated, connection, tenant_id)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_DEPARTMENT_MANAGE,
                    target_type="tenant_department", target_id=department_id,
                    outcome="denied" if error.status == 404 else "conflict", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_DEPARTMENT_MANAGE,
                    target_type="tenant_department", target_id=department_id, outcome="failed",
                    reason="DEPARTMENT_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "DEPARTMENT_CONFLICT", "部门编码已存在") from None
            raise

    def change_department_status(
        self, tenant_id: str, department_id: str, token: str | None, *, platform: bool,
        request_id: str, data: EntityStatusChange,
    ) -> DepartmentView:
        return self._change_entity_status("department", tenant_id, department_id, token, platform, request_id, data)

    def _actor(self, connection, token: str | None, tenant_id: str, platform: bool) -> ActorContext:
        if platform:
            return resolve_platform_actor(connection, token, tenant_id)
        return resolve_tenant_actor(TenantAuthRepository(connection), token)

    def _change_entity_status(
        self, kind: str, tenant_id: str, entity_id: str, token: str | None,
        platform: bool, request_id: str, data: EntityStatusChange,
    ) -> OrganizationView | StoreView | DepartmentView:
        action = {
            "organization": TENANT_ORGANIZATION_MANAGE,
            "store": TENANT_STORE_MANAGE,
            "department": TENANT_DEPARTMENT_MANAGE,
        }[kind]
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, action)
                repository = TenantOperationsRepository(connection)
                finder = {
                    "organization": repository.find_organization,
                    "store": repository.find_store,
                    "department": repository.find_department,
                }[kind]
                row = finder(tenant_id, entity_id, for_update=True)
                if row is None:
                    raise _not_found()
                if kind == "organization" and not scope_allows_organization(actor, entity_id):
                    raise _not_found()
                if kind == "store" and not scope_allows_store(actor, row["organization_id"], entity_id):
                    raise _not_found()
                if kind == "department" and not scope_allows_department_manage(
                    actor, row["organization_id"], row["store_id"], entity_id,
                ):
                    raise _not_found()
                before = _entity_data(kind, row, connection, tenant_id)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "资料已被更新")
                if row["status"] == data.status or {row["status"], data.status} not in (
                    {"active", "disabled"},
                ):
                    raise AccessError(409, "INVALID_TRANSITION", "当前状态无法转换为目标状态")
                now = now_utc()
                setter = {
                    "organization": repository.set_organization_status,
                    "store": repository.set_store_status,
                    "department": repository.set_department_status,
                }[kind]
                setter(tenant_id, entity_id, data.status, now)
                updated = finder(tenant_id, entity_id)
                audit_success(
                    connection, request_id=request_id, action=action,
                    target_type=f"tenant_{kind}", target_id=entity_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    reason=data.reason, before=before, after=_entity_data(kind, updated, connection, tenant_id),
                )
                return {
                    "organization": _organization,
                    "store": _store,
                    "department": _department,
                }[kind](updated, connection, tenant_id)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=action,
                    target_type=f"tenant_{kind}", target_id=entity_id,
                    outcome="denied" if error.status == 404 else "conflict", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise


def _organization(row: dict, connection, tenant_id: str) -> OrganizationView:
    return OrganizationView(
        id=row["id"], tenant_id=row["tenant_id"], code=row["code"], name=row["name"],
        status=row["status"], effective_status=TenantOperationsRepository(connection).organization_effective(
            tenant_id, row["id"],
        ), version=row["version"],
    )


def _store(row: dict, connection, tenant_id: str) -> StoreView:
    return StoreView(
        id=row["id"], tenant_id=row["tenant_id"], organization_id=row["organization_id"],
        code=row["code"], name=row["name"], address=row["address"], confirmed_by=row["confirmed_by"],
        status=row["status"], effective_status=TenantOperationsRepository(connection).store_effective(
            tenant_id, row["organization_id"], row["id"],
        ), version=row["version"],
    )


def _department(row: dict, connection, tenant_id: str) -> DepartmentView:
    return DepartmentView(
        id=row["id"], tenant_id=row["tenant_id"], organization_id=row["organization_id"],
        store_id=row["store_id"], code=row["code"], name=row["name"], scope=row["scope"],
        status=row["status"], effective_status=TenantOperationsRepository(connection).department_effective(
            tenant_id, row["organization_id"], row["store_id"], row["id"],
        ), version=row["version"],
    )


def _organization_data(row: dict, connection, tenant_id: str) -> dict:
    return _organization(row, connection, tenant_id).model_dump(mode="json", by_alias=True)


def _store_data(row: dict, connection, tenant_id: str) -> dict:
    return _store(row, connection, tenant_id).model_dump(mode="json", by_alias=True)


def _department_data(row: dict, connection, tenant_id: str) -> dict:
    return _department(row, connection, tenant_id).model_dump(mode="json", by_alias=True)


def _entity_data(kind: str, row: dict, connection, tenant_id: str) -> dict:
    return {
        "organization": _organization_data,
        "store": _store_data,
        "department": _department_data,
    }[kind](row, connection, tenant_id)


def _page(rows: list[dict], page: int, page_size: int) -> list[dict]:
    return rows[(page - 1) * page_size:page * page_size]


def _not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")
