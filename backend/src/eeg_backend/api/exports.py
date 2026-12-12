"""Authenticated one-shot desktop conversions; responses always release their lease."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from pydantic import ValidationError

from eeg_backend.api.auth import require_user
from eeg_backend.domain.auth import PublicUser
from eeg_backend.domain.exports import BatchExportRequest, ExportError, ExportJobView, ExportRequest

router = APIRouter(tags=["exports"])
User = Annotated[PublicUser, Depends(require_user)]


class ExportFileResponse(FileResponse):
    def __init__(self, lease):
        self.lease = lease
        super().__init__(lease.path, filename=lease.filename, media_type="application/octet-stream")

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.lease.release()


@router.post(
    "/api/patients/{patient_id}/records/{record_id}/exports",
    response_model=ExportJobView,
    status_code=202,
)
def create(patient_id: str, record_id: int, body: dict, request: Request, user: User):
    try:
        values = ExportRequest.model_validate(body)
    except ValidationError:
        raise ExportError(
            "invalid_format"
            if body.get("format", "edf") not in ("edf", "bdf")
            else "invalid_request",
            "请选择 EDF 或 BDF 格式并提供有效请求键",
            422,
        ) from None
    job = request.app.state.exports.create(user.id, patient_id, record_id, values)
    request.state.audit_related = job.job_id
    return job


@router.post("/api/exports/batch", response_model=ExportJobView, status_code=202)
def create_batch(body: dict, request: Request, user: User):
    try:
        values = BatchExportRequest.model_validate(body)
    except ValidationError:
        raise ExportError(
            "invalid_request", "请选择 2 至 100 条不同检查及有效导出格式和请求键", 422
        ) from None
    job = request.app.state.exports.create_batch(user.id, values)
    request.state.audit_related = job.job_id
    request.state.audit_object = job.job_id
    return job


@router.get("/api/exports/{job_id}", response_model=ExportJobView)
def status(job_id: str, request: Request, user: User):
    return request.app.state.exports.get(user.id, job_id)


@router.delete("/api/exports/{job_id}", response_model=ExportJobView)
def cancel(job_id: str, request: Request, user: User):
    return request.app.state.exports.cancel(user.id, job_id)


@router.get("/api/exports/{job_id}/download")
def download(job_id: str, request: Request, user: User):
    lease = request.app.state.exports.acquire_download(user.id, job_id)
    request.state.audit_related = job_id
    return ExportFileResponse(lease)
