"""Authenticated local report previews and one-click PDF exports."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import ValidationError

from eeg_backend.api.auth import COOKIE_NAME, Database, require_user
from eeg_backend.application.auth import token_digest
from eeg_backend.application.spectral_reports import AnalysisInput, ReportEdits, report_recording
from eeg_backend.domain.auth import PublicUser
from eeg_backend.domain.patients import PatientError

router = APIRouter(tags=["spectral reports"])
User = Annotated[PublicUser, Depends(require_user)]


def _session(request):
    return token_digest(request.cookies[COOKIE_NAME])


@router.get("/api/patients/{patient_id}/records/{record_id}/spectral-report-options")
def options(patient_id: str, record_id: int, request: Request, db: Database, _user: User):
    _, recording = report_recording(db, request.app.state.settings, patient_id, record_id)
    return recording.options()


@router.post("/api/patients/{patient_id}/records/{record_id}/spectral-reports", status_code=202)
def start(patient_id: str, record_id: int, body: dict, request: Request, db: Database, user: User):
    try:
        values = AnalysisInput.model_validate(body)
    except ValidationError:
        raise PatientError(422, "请检查分析范围和通道；频谱分析使用 4 秒窗及 50% 重叠") from None
    return request.app.state.spectral_reports.start(
        db, _session(request), user.id, patient_id, record_id, values,
    )


@router.get("/api/spectral-reports/{report_id}")
def status(report_id: UUID, request: Request, db: Database, _user: User):
    return request.app.state.spectral_reports.view(db, report_id, _session(request))


@router.delete("/api/spectral-reports/{report_id}", status_code=204)
def remove(report_id: UUID, request: Request, _user: User):
    request.app.state.spectral_reports.remove(report_id, _session(request))


@router.post("/api/spectral-reports/{report_id}/pdf")
def pdf(report_id: UUID, body: dict, request: Request, db: Database, _user: User):
    try:
        edits = ReportEdits.model_validate(body)
    except ValidationError:
        raise PatientError(422, "请填写批注和报告医师签名，并检查各字段长度和字符") from None
    artifact, number = request.app.state.spectral_reports.prepare_pdf(
        db, report_id, _session(request), edits,
    )
    request.state.audit_object = number
    return {"url": f"/api/spectral-reports/{report_id}/pdf/{artifact}/download"}


@router.get("/api/spectral-reports/{report_id}/pdf/{artifact_id}/download")
def download(report_id: UUID, artifact_id: UUID, request: Request, db: Database, _user: User):
    content, number, record_id = request.app.state.spectral_reports.download(
        db, report_id, artifact_id, _session(request),
    )
    request.state.audit_object = str(record_id)
    request.state.audit_related = number
    return Response(
        content, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{number}.pdf"'},
    )
