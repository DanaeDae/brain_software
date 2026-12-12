from dataclasses import asdict
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from eeg_backend.api.account_management import Admin
from eeg_backend.api.auth import Database, require_user
from eeg_backend.application import acquisition_box as box_service
from eeg_backend.application import settings
from eeg_backend.domain.acquisition_box import (
    Candidate,
    ConnectionEvent,
    DeviceStatus,
    DiagnosticOperation,
    ImpedanceInput,
    ImpedanceSnapshot,
    PairInput,
    PairResult,
    ProbeTiming,
    SearchInput,
    StatusInput,
)
from eeg_backend.domain.auth import PublicUser
from eeg_backend.domain.settings import (
    AcquisitionBoxInfo,
    AcquisitionBoxInput,
    BandpassPresetInfo,
    BandpassPresetInput,
    InstitutionInfo,
    InstitutionInput,
    MontageInfo,
    MontageInput,
    ScreenCalibrationImport,
    ScreenCalibrationInfo,
    ScreenCalibrationInput,
)
from eeg_backend.infrastructure.devices import ab32
from eeg_backend.runtime.release import ReleaseInfo, ReleaseInfoError, read_release_info

router = APIRouter(tags=["settings"], dependencies=[Depends(require_user)])
CurrentUser = Annotated[PublicUser, Depends(require_user)]


@router.get("/api/settings/bandpass-presets", response_model=list[BandpassPresetInfo])
def bandpass_presets(db: Database):
    return settings.list_bandpass_presets(db)


@router.post("/api/settings/bandpass-presets", response_model=BandpassPresetInfo, status_code=201)
def create_bandpass_preset(values: BandpassPresetInput, db: Database):
    try:
        return settings.save_bandpass_preset(db, values)
    except settings.BandpassPresetConflict as error:
        raise HTTPException(409, str(error)) from None


@router.get("/api/settings/institution", response_model=InstitutionInfo)
def institution(db: Database):
    return settings.get_institution(db)


@router.put("/api/settings/institution", response_model=InstitutionInfo)
def update_institution(values: InstitutionInput, db: Database, user: Admin):
    return settings.save_institution(db, values, user.id)


@router.get("/api/system/info", response_model=ReleaseInfo)
def system_info():
    try:
        return read_release_info()
    except ReleaseInfoError:
        raise HTTPException(503, "版本信息暂不可用") from None


@router.get("/api/settings/screen-calibrations", response_model=list[ScreenCalibrationInfo])
def screen_calibrations(db: Database):
    return settings.list_screen_calibrations(db)


@router.put("/api/settings/screen-calibrations", response_model=ScreenCalibrationInfo)
def update_screen_calibration(values: ScreenCalibrationInput, db: Database, user: CurrentUser):
    return settings.save_screen_calibration(db, values, user.id)


@router.post("/api/settings/screen-calibrations/import", response_model=list[ScreenCalibrationInfo])
def import_screen_calibrations(values: ScreenCalibrationImport, db: Database, user: CurrentUser):
    return settings.import_screen_calibrations(db, values.items, user.id)


@router.get("/api/settings/acquisition-box", response_model=AcquisitionBoxInfo)
def acquisition_box(db: Database):
    return settings.get_acquisition_box(db)


@router.put("/api/settings/acquisition-box", response_model=AcquisitionBoxInfo)
def update_acquisition_box(values: AcquisitionBoxInput, db: Database, user: CurrentUser):
    return settings.save_acquisition_box(db, values, user.id)


@router.delete("/api/settings/acquisition-box/pairing", response_model=AcquisitionBoxInfo)
def unpair_acquisition_box(
    request: Request, db: Database, user: CurrentUser,
    expected_paired_device_id: Annotated[int | None, Query(gt=0)] = None,
):
    if expected_paired_device_id is not None:
        request.state.audit_object = str(expected_paired_device_id)
    fields = {"device_id": expected_paired_device_id}
    try:
        result = settings.save_acquisition_box(
            db, None, user.id, expected_device_id=expected_paired_device_id
        )
    except settings.AcquisitionBoxConflict as error:
        record_box_event(request, "acquisition_box_unpair", reason="conflict", **fields)
        raise HTTPException(409, str(error)) from None
    except SQLAlchemyError:
        record_box_event(request, "acquisition_box_unpair", reason="database_error", **fields)
        raise
    record_box_event(request, "acquisition_box_unpair", reason="success", **fields)
    return result


def record_box_event(request: Request, event: str, *, started: float | None = None, **fields):
    diagnostics = request.app.state.diagnostics
    if diagnostics is not None:
        if started is not None:
            fields["elapsed_ms"] = int((monotonic() - started) * 1000)
        diagnostics.record(event, **fields)


def device_network_error(error: ab32.DeviceNetworkError) -> HTTPException:
    if isinstance(error, ab32.DeviceAddressError):
        return HTTPException(422, str(error))
    if isinstance(error, ab32.DeviceNetworkBusy):
        return HTTPException(429, str(error))
    return HTTPException(424, str(error))


@router.post("/api/settings/acquisition-box/search", response_model=list[Candidate])
def search_acquisition_boxes(values: SearchInput, request: Request):
    started = monotonic()
    ip = values.ip_address
    fields = {
        "mode": "automatic" if ip is None else "manual",
        "ip_address": str(ip) if ip is not None else None,
    }
    try:
        results = ab32.discover(ip)
    except ab32.DeviceNetworkError as error:
        record_box_event(
            request, "acquisition_box_search", started=started, reason=error.reason, **fields,
        )
        raise device_network_error(error) from None
    record_box_event(
        request, "acquisition_box_search", started=started, count=len(results),
        reason="success" if results else "no_devices", **fields,
    )
    return results


@router.post("/api/settings/acquisition-box/pairing", response_model=PairResult)
def pair_acquisition_box(values: PairInput, request: Request, db: Database, user: CurrentUser):
    started = monotonic()
    fields = {"started": started, "ip_address": str(values.ip_address)}
    timing = ProbeTiming()
    try:
        result = box_service.pair_device(db, values, user.id, timing=timing.identity)
        request.state.audit_object = str(result.device.id)
    except box_service.PairingConflict as error:
        record_box_event(
            request, "acquisition_box_pairing", reason=error.reason, **fields, **asdict(timing),
        )
        raise HTTPException(409, str(error)) from None
    except ab32.DeviceNetworkError as error:
        record_box_event(
            request, "acquisition_box_pairing", reason=error.reason, **fields, **asdict(timing),
        )
        raise device_network_error(error) from None
    except SQLAlchemyError:
        record_box_event(
            request, "acquisition_box_pairing", reason="database_error", **fields, **asdict(timing),
        )
        raise
    result.battery_pct, battery_reason = box_service.read_battery(
        values.ip_address, timing=timing.battery,
    )
    record_box_event(
        request, "acquisition_box_pairing", reason="success", device_id=result.device.id, **fields,
        battery_pct=result.battery_pct, battery_reason=battery_reason, **asdict(timing),
    )
    return result


@router.post("/api/settings/acquisition-box/status", response_model=DeviceStatus)
def acquisition_box_status(values: StatusInput, request: Request, db: Database):
    try:
        return box_service.device_status(db, values, diagnostics=request.app.state.diagnostics)
    except SQLAlchemyError:
        record_box_event(
            request, "acquisition_box_status", reason="database_error",
            confirm_only=values.confirm_only, probe_id=values.probe_id,
        )
        raise


@router.post("/api/settings/acquisition-box/connection-event", status_code=204)
def acquisition_box_connection_event(values: ConnectionEvent, request: Request):
    record_box_event(request, "acquisition_box_connection", **values.model_dump())
    return Response(status_code=204)


@router.post("/api/settings/acquisition-box/impedance", status_code=202)
def start_acquisition_box_impedance(
    values: ImpedanceInput, request: Request, db: Database, user: CurrentUser,
):
    try:
        request.app.state.impedance.start(user.id, values.session_id, values.device_id, db)
        return {"session_id": values.session_id}
    except box_service.PairingConflict as error:
        raise HTTPException(409, str(error)) from None
    except ab32.DeviceNetworkError as error:
        raise device_network_error(error) from None


@router.get(
    "/api/settings/acquisition-box/impedance/{session_id}", response_model=ImpedanceSnapshot,
)
def read_acquisition_box_impedance(session_id: UUID, request: Request, user: CurrentUser):
    try:
        return ImpedanceSnapshot(reading=request.app.state.impedance.read(user.id, session_id))
    except box_service.PairingConflict as error:
        raise HTTPException(409, str(error)) from None
    except ab32.DeviceNetworkError as error:
        raise device_network_error(error) from None


@router.delete("/api/settings/acquisition-box/impedance/{session_id}", status_code=204)
def stop_acquisition_box_impedance(
    session_id: UUID, request: Request, db: Database, user: CurrentUser,
):
    try:
        request.app.state.impedance.stop(user.id, session_id, db)
        return Response(status_code=204)
    except box_service.PairingConflict as error:
        raise HTTPException(409, str(error)) from None
    except ab32.DeviceNetworkError as error:
        raise device_network_error(error) from None


@router.post("/api/settings/acquisition-box/diagnostics/{operation}")
def acquisition_box_diagnostics(
    operation: DiagnosticOperation, request: Request, response: Response,
    db: Database, _admin: Admin,
):
    started = monotonic()
    timing = ProbeTiming()
    reason = None
    device_id = None
    try:
        device_id, data = box_service.read_diagnostics(db, operation, timing=timing)
    except box_service.PairingConflict as error:
        reason = error.reason
        raise HTTPException(409, str(error)) from None
    except ab32.DeviceNetworkError as error:
        reason = error.reason
        raise device_network_error(error) from None
    except SQLAlchemyError:
        reason = "database_error"
        raise
    else:
        reason = "success"
        if operation == "battery" and ab32.battery_percentage_from_fields(data) is None:
            reason = "invalid_battery"
        elif data.get("board_connected") is False:
            reason = "offline"
    finally:
        event = (
            "acquisition_box_battery_diagnostic" if operation == "battery"
            else "acquisition_box_diagnostic"
        )
        record_box_event(
            request, event, started=started, operation=operation, device_id=device_id,
            reason=reason, **asdict(timing),
        )
    response.headers["Cache-Control"] = "no-store"
    return {"operation": operation, "elapsed_ms": int((monotonic() - started) * 1000), "data": data}


@router.get("/api/settings/montages", response_model=list[MontageInfo])
def montages(db: Database):
    return settings.list_montages(db)


@router.put("/api/settings/montages/{scheme_id}", response_model=MontageInfo)
def update_montage(scheme_id: UUID, values: MontageInput, request: Request, db: Database):
    try:
        return settings.save_montage(db, str(scheme_id), values, montage_channel_counts(request))
    except settings.MontageConflict as error:
        raise HTTPException(409, str(error)) from None


@router.delete("/api/settings/montages/{scheme_id}", status_code=204)
def remove_montage(
    scheme_id: UUID, request: Request, db: Database, version: Annotated[int, Query(ge=1, lt=2**63)],
):
    try:
        settings.delete_montage(db, str(scheme_id), version, montage_channel_counts(request))
    except settings.MontageConflict as error:
        raise HTTPException(409, str(error)) from None


def montage_channel_counts(request: Request) -> tuple[int, ...]:
    profile = request.app.state.product_profile
    if profile is None:
        raise HTTPException(503, "产品规格暂不可用，请重启工作站")
    return profile.channel_counts
