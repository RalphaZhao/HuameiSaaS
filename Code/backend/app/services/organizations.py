from datetime import datetime
from uuid import uuid4

import pymysql

from app.database import Database
from app.database.tenant_auth import TenantAuthRepository
from app.database.tenant_operations import TenantOperationsRepository
from app.models.access import (
    DepartmentCreate,
    DepartmentList,
    DepartmentUpdate,
    DepartmentView,
    EntityStatusChange,
    OrganizationCreate,
    OrganizationList,
    OrganizationUpdate,
    OrganizationView,
    StoreCreate,
    StoreList,
    StoreUpdate,
    StoreView,
)
from app.services.access import (
    AccessError,
    ActorContext,
    audit_success,
    now_utc,
    record_failure,
    require_action,
    scope_allows_department,
    scope_allows_organization,
    scope_allows_organization_manage,
    scope_allows_store,
    scope_allows_store_manage,
    scope_allows_tenant_global,
)
from app.services.actors import resolve_platform_actor, resolve_tenant_actor
from app.services.tenancy_rules import (
    TENANT_DEPARTMENT_MANAGE,
    TENANT_DEPARTMENT_READ,
    TENANT_ORGANIZATION_CREATE,
    TENANT_ORGANIZATION_MANAGE,
    TENANT_ORGANIZATION_READ,
    TENANT_STORE_MANAGE,
    TENANT_STORE_READ,
    normalize_code,
)


class OrganizationService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_organizations(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        query: str, status: str | None, page: int, page_size: int,
    ) -> OrganizationList:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_ORGANIZATION_READ)
            rows = TenantOperationsRepository(connection).list_organizations(tenant_id, query, status)
            allowed = [row for row in rows if scope_allows_organization(actor, row["id"])]
            items = [_organization(row, connection, tenant_id) for row in _page(allowed, page, page_size)]
            return OrganizationList(items=items, total=len(allowed), page=page, page_size=page_size)

    def organization_detail(
        self, tenant_id: str, organization_id: str, token: str | None, *, platform: bool,
        request_id: str,
    ) -> OrganizationView:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_ORGANIZATION_READ)
            if not scope_allows_organization(actor, organization_id):
                raise _not_found()
            row = TenantOperationsRepository(connection).find_organization(tenant_id, organization_id)
            if row is None:
                raise _not_found()
            return _organization(row, connection, tenant_id)

    def create_organization(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        data: OrganizationCreate,
    ) -> OrganizationView:
        actor = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_ORGANIZATION_CREATE)
                if not scope_allows_tenant_global(actor):
                    raise _not_found()
                repository = TenantOperationsRepository(connection)
                now = now_utc()
                organization_id = str(uuid4())
                code = normalize_code(data.code)
                repository.create_organization(
                    organization_id, tenant_id, code, code, data.name.strip(), now,
                )
                row = repository.find_organization(tenant_id, organization_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_ORGANIZATION_CREATE,
                    target_type="tenant_organization", target_id=organization_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    after=_organization_data(row, connection, tenant_id),
                )
                return _organization(row, connection, tenant_id)
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_ORGANIZATION_CREATE,
                    target_type="tenant_organization", target_id=tenant_id, outcome="failed",
                    reason="ORGANIZATION_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "ORGANIZATION_CONFLICT", "机构编码已存在") from None
            raise

    def update_organization(
        self, tenant_id: str, organization_id: str, token: str | None, *, platform: bool,
        request_id: str, data: OrganizationUpdate,
    ) -> OrganizationView:
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_ORGANIZATION_MANAGE)
                if not scope_allows_organization_manage(actor, organization_id):
                    raise _not_found()
                repository = TenantOperationsRepository(connection)
                row = repository.find_organization(tenant_id, organization_id, for_update=True)
                if row is None:
                    raise _not_found()
                before = _organization_data(row, connection, tenant_id)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "机构资料已被更新")
                code = normalize_code(data.code)
                now = now_utc()
                repository.update_organization(tenant_id, organization_id, code, code, data.name.strip(), now)
                updated = repository.find_organization(tenant_id, organization_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_ORGANIZATION_MANAGE,
                    target_type="tenant_organization", target_id=organization_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    before=before, after=_organization_data(updated, connection, tenant_id),
                )
                return _organization(updated, connection, tenant_id)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_ORGANIZATION_MANAGE,
                    target_type="tenant_organization", target_id=organization_id,
                    outcome="denied" if error.status == 404 else "conflict", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_ORGANIZATION_MANAGE,
                    target_type="tenant_organization", target_id=organization_id, outcome="failed",
                    reason="ORGANIZATION_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "ORGANIZATION_CONFLICT", "机构编码已存在") from None
            raise

    def change_organization_status(
        self, tenant_id: str, organization_id: str, token: str | None, *, platform: bool,
        request_id: str, data: EntityStatusChange,
    ) -> OrganizationView:
        return self._change_entity_status(
            "organization", tenant_id, organization_id, token, platform, request_id, data,
        )

    def list_stores(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str,
        query: str, status: str | None, page: int, page_size: int,
    ) -> StoreList:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_STORE_READ)
            rows = TenantOperationsRepository(connection).list_stores(tenant_id, query, status)
            allowed = [
                row for row in rows
                if scope_allows_store(actor, row["organization_id"], row["id"])
            ]
            items = [_store(row, connection, tenant_id) for row in _page(allowed, page, page_size)]
            return StoreList(items=items, total=len(allowed), page=page, page_size=page_size)

    def store_detail(
        self, tenant_id: str, store_id: str, token: str | None, *, platform: bool, request_id: str,
    ) -> StoreView:
        with self._database.transaction() as connection:
            actor = self._actor(connection, token, tenant_id, platform)
            tenant_id = actor.tenant_id if not platform else tenant_id
            require_action(actor, TENANT_STORE_READ)
            row = TenantOperationsRepository(connection).find_store(tenant_id, store_id)
            if row is None or not scope_allows_store(actor, row["organization_id"], store_id):
                raise _not_found()
            return _store(row, connection, tenant_id)

    def create_store(
        self, tenant_id: str, token: str | None, *, platform: bool, request_id: str, data: StoreCreate,
    ) -> StoreView:
        actor = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_STORE_MANAGE)
                repository = TenantOperationsRepository(connection)
                organization = repository.find_organization(tenant_id, str(data.organization_id))
                if organization is None or not scope_allows_organization_manage(actor, str(data.organization_id)):
                    raise _not_found()
                now = now_utc()
                store_id = str(uuid4())
                code = normalize_code(data.code)
                repository.create_store(
                    store_id, tenant_id, str(data.organization_id), code, code, data.name.strip(),
                    data.address.strip(), data.confirmed_by.strip(), now,
                )
                row = repository.find_store(tenant_id, store_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_STORE_MANAGE,
                    target_type="tenant_store", target_id=store_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    after=_store_data(row, connection, tenant_id),
                )
                return _store(row, connection, tenant_id)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_STORE_MANAGE,
                    target_type="tenant_store", target_id=str(data.organization_id), outcome="denied",
                    reason=error.code, tenant_id=None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_STORE_MANAGE,
                    target_type="tenant_store", target_id=str(data.organization_id), outcome="failed",
                    reason="STORE_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "STORE_CONFLICT", "门店编码已存在") from None
            raise

    def update_store(
        self, tenant_id: str, store_id: str, token: str | None, *, platform: bool,
        request_id: str, data: StoreUpdate,
    ) -> StoreView:
        actor = None
        before = None
        try:
            with self._database.transaction() as connection:
                actor = self._actor(connection, token, tenant_id, platform)
                tenant_id = actor.tenant_id if not platform else tenant_id
                require_action(actor, TENANT_STORE_MANAGE)
                repository = TenantOperationsRepository(connection)
                row = repository.find_store(tenant_id, store_id, for_update=True)
                if row is None or not scope_allows_store_manage(
                    actor, row["organization_id"], store_id,
                ):
                    raise _not_found()
                target_organization_id = str(data.organization_id)
                organization = repository.find_organization(tenant_id, target_organization_id)
                if organization is None:
                    raise _not_found()
                same_organization = target_organization_id == row["organization_id"]
                if same_organization:
                    if not scope_allows_store_manage(actor, row["organization_id"], store_id):
                        raise _not_found()
                else:
                    if not scope_allows_organization_manage(actor, row["organization_id"]):
                        raise _not_found()
                    if not scope_allows_organization_manage(actor, target_organization_id):
                        raise _not_found()
                before = _store_data(row, connection, tenant_id)
                if row["version"] != data.version:
                    raise AccessError(409, "VERSION_CONFLICT", "门店资料已被更新")
                code = normalize_code(data.code)
                now = now_utc()
                repository.update_store(
                    tenant_id, store_id, str(data.organization_id), code, code, data.name.strip(),
                    data.address.strip(), data.confirmed_by.strip(), now,
                )
                updated = repository.find_store(tenant_id, store_id)
                audit_success(
                    connection, request_id=request_id, action=TENANT_STORE_MANAGE,
                    target_type="tenant_store", target_id=store_id, tenant_id=tenant_id,
                    now=now, actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                    before=before, after=_store_data(updated, connection, tenant_id),
                )
                return _store(updated, connection, tenant_id)
        except AccessError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_STORE_MANAGE,
                    target_type="tenant_store", target_id=store_id,
                    outcome="denied" if error.status == 404 else "conflict", reason=error.code,
                    tenant_id=tenant_id if error.status != 404 else None,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            raise
        except pymysql.err.IntegrityError as error:
            if actor:
                record_failure(
                    self._database, request_id=request_id, action=TENANT_STORE_MANAGE,
                    target_type="tenant_store", target_id=store_id, outcome="failed",
                    reason="STORE_CONFLICT", tenant_id=tenant_id,
                    actor_member_id=actor.member_id, actor_account_id=actor.account_id,
                )
            if error.args[0] == 1062:
                raise AccessError(409, "STORE_CONFLICT", "门店编码已存在") from None
            raise

    def change_store_status(
        self, tenant_id: str, store_id: str, token: str | None, *, platform: bool,
        request_id: str, data: EntityStatusChange,
    ) -> StoreView:
        return self._change_entity_status("store", tenant_id, store_id, token, platform, request_id, data)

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
                if kind == "organization" and not scope_allows_organization_manage(actor, entity_id):
                    raise _not_found()
                if kind == "store" and not scope_allows_store_manage(actor, row["organization_id"], entity_id):
                    raise _not_found()
                if kind == "department" and not scope_allows_department(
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
