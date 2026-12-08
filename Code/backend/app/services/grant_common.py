from datetime import UTC, datetime

from app.services.access import AccessError


def utc_naive(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC).replace(tzinfo=None)
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def grant_status(row: dict, at: datetime) -> str:
    if row["status"] == "revoked":
        return "revoked"
    if at < row["valid_from"]:
        return "pending"
    if at >= row["valid_until"] or row["status"] == "expired":
        return "expired"
    return "effective"


def scope_covers(
    grant: dict, scope_type: str, organization_id: str | None, store_id: str | None,
    department_id: str | None,
) -> bool:
    grant_type = grant["scope_type"]
    if grant_type == "tenant":
        return True
    if organization_id is None or grant["scope_organization_id"] != organization_id:
        return False
    if grant_type == "organization":
        return True
    if store_id is None or grant["scope_store_id"] != store_id:
        return False
    if grant_type == "store":
        return True
    return department_id is not None and grant["scope_department_id"] == department_id


def not_found() -> AccessError:
    return AccessError(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号无权访问")