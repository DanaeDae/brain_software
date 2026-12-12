import json
import os
import struct
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from eeg_backend.acquisition.recording import export_recording
from eeg_backend.acquisition.spectrum import SpectrumSource
from eeg_backend.api.auth import Database, require_user
from eeg_backend.application import patients
from eeg_backend.domain.acquisition import INTERNAL_RECORD_SOURCES
from eeg_backend.domain.patients import (
    PatientDeletion,
    PatientDetail,
    PatientError,
    PatientFilters,
    PatientPage,
    PatientWriteInput,
    RecordDetail,
    RecordFilters,
    RecordPage,
    RecordSummary,
)
from eeg_backend.infrastructure.persistence.models import AcquisitionSession

router = APIRouter(prefix="/api/patients", tags=["patients"], dependencies=[Depends(require_user)])


class TemporaryFileResponse(FileResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            Path(self.path).unlink(missing_ok=True)


@router.get("", response_model=PatientPage)
def listing(filters: Annotated[PatientFilters, Query()], db: Database):
    return patients.list_patients(db, filters)


@router.post("", response_model=PatientDetail, status_code=201)
def create(
    values: PatientWriteInput,
    request: Request,
    db: Database,
    confirm_duplicate: bool = False,
    request_key: Annotated[UUID | None, Header(alias="X-Idempotency-Key")] = None,
):
    patient = patients.create_patient(
        db,
        values,
        confirm_duplicate=confirm_duplicate,
        request_key=str(request_key) if request_key else None,
    )

    request.state.audit_object = patient.id
    return patient


@router.post("/delete", status_code=204)
def remove(values: PatientDeletion, request: Request, db: Database):
    affected = patients.delete_patients(db, values.ids)
    request.state.audit_object = affected or ""
    return Response(status_code=204)


@router.get("/records", response_model=RecordPage)
def all_records(filters: Annotated[RecordFilters, Query()], request: Request, db: Database):
    return patients.list_all_records(db, filters, request.app.state.settings)


@router.get("/next-id")
def next_id(db: Database):
    return patients.next_patient_id(db)


@router.put("/{patient_id}", response_model=PatientDetail)
def edit(patient_id: str, values: PatientWriteInput, db: Database):
    return patients.update_patient(db, patient_id, values)


@router.get("/{patient_id}", response_model=PatientDetail)
def detail(patient_id: str, db: Database):
    return patients.patient_detail(db, patient_id)


@router.get("/{patient_id}/records", response_model=list[RecordSummary])
def records(patient_id: str, request: Request, db: Database):
    return patients.list_records(db, patient_id, request.app.state.settings)


@router.api_route("/{patient_id}/records/{record_id}/download", methods=["GET", "HEAD"])
def download(patient_id: str, record_id: int, request: Request, db: Database):
    record = patients.get_record(db, patient_id, record_id)
    path = patients.record_path(record, request.app.state.settings)
    if path is None:
        raise PatientError(404, "记录文件不存在或不可访问")
    if record.source_type in INTERNAL_RECORD_SOURCES:
        session = db.get(AcquisitionSession, record.acquisition_session_id)
        if session is None:
            raise PatientError(409, "采集记录不存在")
        descriptor, temporary = tempfile.mkstemp(suffix=".eegrecord.zip")
        os.close(descriptor)
        destination = Path(temporary)
        try:
            export_recording(
                path, destination, session_id=session.id, source_type=record.source_type
            )
        except (OSError, ValueError):
            destination.unlink(missing_ok=True)
            raise PatientError(409, "记录完整性检查失败") from None
        return TemporaryFileResponse(
            destination,
            media_type="application/zip",
            filename=record.filename,
            background=BackgroundTask(destination.unlink, missing_ok=True),
        )
    return FileResponse(path, media_type="application/octet-stream", filename=record.filename)


@router.delete("/{patient_id}/records/{record_id}", status_code=204)
def remove_record(patient_id: str, record_id: int, request: Request, db: Database):
    record = patients.get_record(db, patient_id, record_id)
    if record.acquisition_session_id:
        owner = db.get(AcquisitionSession, record.acquisition_session_id)
        if owner is None:
            raise PatientError(409, "采集记录不存在")
    patients.delete_record(db, patient_id, record_id)
    return Response(status_code=204)


@router.get("/{patient_id}/records/{record_id}/playback")
def playback_info(patient_id: str, record_id: int, request: Request, db: Database):
    from eeg_backend.application.playback import playback_metadata

    owner = require_user(request, db).id
    diagnostics = request.app.state.diagnostics
    try:
        result = playback_metadata(db, request.app.state.settings, owner, patient_id, record_id)
    except Exception:
        if diagnostics is not None:
            diagnostics.record("playback_failed")
        raise
    if diagnostics is not None:
        diagnostics.record("playback_loaded")
    return result


@router.get("/{patient_id}/records/{record_id}/playback/samples")
def playback_samples(
    patient_id: str,
    record_id: int,
    request: Request,
    db: Database,
    start_sample: Annotated[int, Query(ge=0)],
    count: Annotated[int, Query(ge=1, le=20000)],
    format: Literal["json", "binary"] = "json",
):
    from eeg_backend.application.playback import playback_window

    window = playback_window(
        db,
        request.app.state.settings,
        require_user(request, db).id,
        patient_id,
        record_id,
        start_sample,
        count,
        binary=format == "binary",
    )
    if format == "json":
        return window
    # Align the channel-major float64 payload so the renderer can use typed views.
    eeg = window.pop("eeg")
    metadata = json.dumps({**window, "channel_count": eeg.shape[0]},
                          separators=(",", ":"), allow_nan=False).encode()
    header = struct.pack("<I", len(metadata)) + metadata
    body = b"".join((header, bytes(-len(header) % 8), eeg.astype("<f8", copy=False).tobytes()))
    return Response(
        body, media_type="application/octet-stream", headers={"Cache-Control": "no-store"},
    )


@router.get("/{patient_id}/records/{record_id}/playback/fft")
def record_fft(
    patient_id: str,
    record_id: int,
    request: Request,
    db: Database,
    response: Response,
    end_sample: Annotated[int, Query(ge=0)],
    source: SpectrumSource = "filtered",
):
    from eeg_backend.application.playback import playback_spectrum

    response.headers["Cache-Control"] = "no-store"
    return playback_spectrum(
        db, request.app.state.settings, patient_id, record_id, end_sample, source,
    )


@router.get("/{patient_id}/records/{record_id}", response_model=RecordDetail)
def record_detail(patient_id: str, record_id: int, request: Request, db: Database):
    return patients.record_detail(
        db, patient_id, record_id, request.app.state.settings, require_user(request, db).id
    )
