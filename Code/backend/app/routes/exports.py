from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.models.security import ExportJob, ExportJobList, ExportRevokeRequest
from app.routes.access_common import AccessRoute
from app.routes.auth import COOKIE as PLATFORM_COOKIE
from app.routes.tenant_auth import COOKIE as TENANT_COOKIE
from app.services.access import AccessError
from app.services.exports import ExportService


def get_service(request: Request) -> ExportService:
    service = request.app.state.export_service
    if service is None:
        raise AccessError(503, "SERVICE_UNAVAILABLE", "导出服务暂不可用")
    return service


Service = Annotated[ExportService, Depends(get_service)]
platform_router = APIRouter(prefix="/platform/exports", route_class=AccessRoute, tags=["平台导出"])
tenant_router = APIRouter(prefix="/tenant/exports", route_class=AccessRoute, tags=["租户导出"])
Proof = Annotated[str | None, Header(alias="X-Reauth-Proof")]
Idempotency = Annotated[str | None, Header(alias="Idempotency-Key")]


@platform_router.post("/member-directory", response_model=ExportJob, status_code=201)
def export_platform_members(
    service: Service, request: Request, proof: Proof = None,
    idempotency_key: Idempotency = None,
) -> ExportJob:
    job, _ = service.generate_platform(
        "member_directory", request.cookies.get(PLATFORM_COOKIE),
        idempotency_key, proof, request.state.request_id, request.method, request.url.path,
    )
    return job


@platform_router.post("/audit-events", response_model=ExportJob, status_code=201)
def export_platform_audit(
    service: Service, request: Request, proof: Proof = None,
    idempotency_key: Idempotency = None,
) -> ExportJob:
    job, _ = service.generate_platform(
        "audit_events", request.cookies.get(PLATFORM_COOKIE),
        idempotency_key, proof, request.state.request_id, request.method, request.url.path,
    )
    return job


@tenant_router.post("/member-directory", response_model=ExportJob, status_code=201)
def export_tenant_members(
    service: Service, request: Request, proof: Proof = None,
    idempotency_key: Idempotency = None,
) -> ExportJob:
    job, _ = service.generate_tenant(
        "member_directory", request.cookies.get(TENANT_COOKIE),
        idempotency_key, proof, request.state.request_id, request.method, request.url.path,
    )
    return job


@tenant_router.post("/audit-events", response_model=ExportJob, status_code=201)
def export_tenant_audit(
    service: Service, request: Request, proof: Proof = None,
    idempotency_key: Idempotency = None,
) -> ExportJob:
    job, _ = service.generate_tenant(
        "audit_events", request.cookies.get(TENANT_COOKIE),
        idempotency_key, proof, request.state.request_id, request.method, request.url.path,
    )
    return job


@platform_router.get("", response_model=ExportJobList)
def platform_jobs(
    service: Service, request: Request,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ExportJobList:
    return service.jobs(
        "platform", request.cookies.get(PLATFORM_COOKIE), page, page_size,
    )


@platform_router.get("/{job_id}", response_model=ExportJob)
def platform_job(job_id: UUID, service: Service, request: Request) -> ExportJob:
    return service.job(str(job_id), "platform", request.cookies.get(PLATFORM_COOKIE))


@platform_router.post("/{job_id}/download")
def download_platform_job(
    job_id: UUID, service: Service, request: Request, proof: Proof = None,
) -> Response:
    data, filename = service.download(
        str(job_id), "platform", request.cookies.get(PLATFORM_COOKIE), proof,
        request.state.request_id, request.method, request.url.path,
    )
    return _csv_response(data, filename)


@platform_router.post("/{job_id}/revoke", response_model=ExportJob)
def revoke_platform_job(
    job_id: UUID, data: ExportRevokeRequest, service: Service, request: Request,
) -> ExportJob:
    return service.revoke(
        str(job_id), "platform", request.cookies.get(PLATFORM_COOKIE), data.reason,
        request.state.request_id,
    )


@tenant_router.get("", response_model=ExportJobList)
def tenant_jobs(
    service: Service, request: Request,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ExportJobList:
    return service.jobs(
        "tenant", request.cookies.get(TENANT_COOKIE), page, page_size,
    )


@tenant_router.get("/{job_id}", response_model=ExportJob)
def tenant_job(job_id: UUID, service: Service, request: Request) -> ExportJob:
    return service.job(str(job_id), "tenant", request.cookies.get(TENANT_COOKIE))


@tenant_router.post("/{job_id}/download")
def download_tenant_job(
    job_id: UUID, service: Service, request: Request, proof: Proof = None,
) -> Response:
    data, filename = service.download(
        str(job_id), "tenant", request.cookies.get(TENANT_COOKIE), proof,
        request.state.request_id, request.method, request.url.path,
    )
    return _csv_response(data, filename)


@tenant_router.post("/{job_id}/revoke", response_model=ExportJob)
def revoke_tenant_job(
    job_id: UUID, data: ExportRevokeRequest, service: Service, request: Request,
) -> ExportJob:
    return service.revoke(
        str(job_id), "tenant", request.cookies.get(TENANT_COOKIE), data.reason,
        request.state.request_id,
    )


def _csv_response(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
