"""Local administrator endpoints for the AB-32 firmware service."""

import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from threading import Lock
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from eeg_backend.api.account_management import Admin
from eeg_backend.application.acquisition_box import probe_target
from eeg_backend.application.audit import audit_event
from eeg_backend.domain.acquisition import ACTIVE_STATES
from eeg_backend.infrastructure.devices import ab32, ab32_firmware, ab32_usb
from eeg_backend.infrastructure.devices.ab32_firmware import (
    MAX_IMAGE_SIZE,
    FirmwareError,
    Image,
    Version,
    WifiTarget,
)
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionBoxSettings,
    AcquisitionSession,
    Device,
)

router = APIRouter(prefix="/api/admin/acquisition-box-firmware", tags=["firmware"])
Mode = Literal["usb", "wifi"]
Target = WifiTarget | ab32_usb.UsbTarget
TERMINAL = {"success", "failed", "uncertain"}
TARGET_CHANGED = "升级目标已变化，请刷新并核对采集盒。"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    id: str
    mode: Mode
    target: str
    operation: Literal["version", "upgrade"]
    phase: str = "checking"
    progress: int = 5
    version: Version | None = None
    message: str = ""


class FirmwareJobs:
    def __init__(self, acquisition, audit):
        self.acquisition = acquisition
        self.audit = audit
        self.lock = Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ab32-firmware")
        self.job: Job | None = None

    def current(self) -> Job | None:
        with self.lock:
            return self.job

    def busy(self) -> bool:
        job = self.current()
        return job is not None and job.phase not in TERMINAL

    def _change(self, **changes) -> None:
        with self.lock:
            assert self.job is not None
            self.job = replace(self.job, **changes)

    def start(self, job: Job, target: Target, image: Image | None, actor: str) -> Job:
        # Share the acquisition lock during admission so preparation cannot race this check.
        with self.acquisition.lock, Session(self.acquisition.engine) as db:
            self.acquisition.ensure_accepting_work()
            if self.busy() or self.acquisition.impedance_in_progress.is_set():
                raise HTTPException(409, "已有采集盒操作正在进行。")
            if isinstance(target, WifiTarget):
                # Order admission against pairing changes until the job is registered.
                db.execute(text("BEGIN IMMEDIATE"))
                if _wifi_target(db, target.serial) != target:
                    raise HTTPException(409, TARGET_CHANGED)
            active = db.scalar(select(AcquisitionSession.id).where(
                AcquisitionSession.state.in_(ACTIVE_STATES),
            ).limit(1))
            if active is not None:
                raise HTTPException(409, "请结束当前采集后再操作采集盒固件。")
            with self.lock:
                self.job = job
            self.executor.submit(self._run, job, target, image, actor)
        return job

    def _run(self, job: Job, target: Target, image: Image | None, actor: str) -> None:
        phase, message, version = "failed", "", None

        def progress(stage, percent):
            self._change(phase=stage, progress=percent)

        try:
            if isinstance(target, WifiTarget):
                assert image is not None
                version = ab32_firmware.upgrade_wifi(target, image, progress)
            elif image is None:
                version = ab32_usb.read_usb_version(target)
            else:
                version = ab32_usb.upgrade_usb(target, image, progress)
            phase = "success"
        except FirmwareError as error:
            phase = "uncertain" if error.uncertain else "failed"
            message = str(error)
        except ab32.DeviceNetworkError as error:
            message = str(error)
        except Exception as error:
            logger.error("AB-32 firmware operation failed: %s", type(error).__name__)
            phase = "uncertain" if image is not None else "failed"
            message = "操作结果未确认，请重新连接采集盒并刷新版本。"
        finally:
            try:
                if image is not None:
                    audit_event(
                        self.audit, "device.firmware_upgrade", "device", job.target,
                        actor_type="account", actor=actor, operation_id=job.id,
                        result={"success": "success", "uncertain": "unknown"}.get(phase, "failed"),
                        reason=f"{job.mode}_{phase}",
                    )
            finally:
                self._change(
                    phase=phase, progress=100 if phase == "success" else 0,
                    version=version, message=message,
                )

    def shutdown(self) -> None:
        self.executor.shutdown(wait=True)


def _paired_device_id():
    return select(AcquisitionBoxSettings.paired_device_id).where(
        AcquisitionBoxSettings.id == 1,
    ).scalar_subquery()


def _wifi_devices():
    return select(Device).where(Device.firmware_pairing_allowed.is_(True))


def _wifi_target(db: Session, serial: str | None = None) -> WifiTarget | None:
    identity = (
        Device.id == _paired_device_id() if serial is None
        else func.upper(Device.serial_number) == serial
    )
    observed = probe_target(db.scalar(_wifi_devices().where(identity)))
    return WifiTarget(*observed) if observed else None


def _target(mode: Mode, request: Request, serial: str | None = None) -> Target | None:
    if mode == "wifi":
        with Session(request.app.state.engine) as db:
            return _wifi_target(db, serial)
    try:
        return ab32_usb.find_target()
    except (FirmwareError, OSError) as error:
        detail = str(error) if isinstance(error, FirmwareError) else "无法检查 Type-C 设备。"
        raise HTTPException(409, detail) from None


def _identity(target: Target) -> str:
    return target.serial if isinstance(target, WifiTarget) else target.identity


@router.get("/target/{mode}")
def read_target(
    mode: Mode, request: Request, _admin: Admin,
    target: str | None = Query(default=None, min_length=1, max_length=128),
):
    selected = _target(mode, request, target)
    if target is not None and (selected is None or _identity(selected) != target):
        raise HTTPException(409, TARGET_CHANGED)
    if selected is None:
        return None
    info = {"id": _identity(selected), "version": None, "message": ""}
    if isinstance(selected, WifiTarget) and not request.app.state.firmware.busy():
        try:
            info["version"] = asdict(ab32_firmware.read_wifi_version(selected))
        except (FirmwareError, ab32.DeviceNetworkError) as error:
            info["message"] = str(error)
    return info


@router.get("/targets/wifi")
def list_wifi_targets(request: Request, _admin: Admin):
    with Session(request.app.state.engine) as db:
        query = _wifi_devices().order_by((Device.id == _paired_device_id()).desc(), Device.id)
        return [
            {"id": observed[1]} for device in db.scalars(query)
            if (observed := probe_target(device))
        ]


@router.get("/job")
def read_job(request: Request, _admin: Admin):
    return request.app.state.firmware.current()


def _start(
    request: Request, actor: str, mode: Mode, expected_target: str, image: Image | None,
) -> Job:
    target = _target(mode, request, expected_target)
    if target is None or _identity(target) != expected_target:
        raise HTTPException(409, TARGET_CHANGED)
    job = Job(uuid4().hex, mode, expected_target, "upgrade" if image else "version")
    return request.app.state.firmware.start(job, target, image, actor)


@router.post("/version/usb", status_code=202)
def read_usb_version(
    request: Request, admin: Admin, target: str = Query(min_length=1, max_length=128),
):
    return _start(request, admin.username, "usb", target, None)


async def _read_file(request: Request) -> bytes:
    data = bytearray()
    if not re.fullmatch(r"application/octet-stream", request.headers.get("content-type", "")):
        raise HTTPException(415, "请选择固件文件后再升级。")
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_IMAGE_SIZE:
            raise HTTPException(413, "固件文件过大。")
        data.extend(chunk)
    return bytes(data)


@router.post("/jobs/{mode}", status_code=202)
async def start_upgrade(
    mode: Mode, request: Request, admin: Admin, target: str = Query(min_length=1, max_length=128),
):
    if request.app.state.firmware.busy():
        raise HTTPException(409, "已有采集盒操作正在进行。")
    try:
        data = await asyncio.wait_for(_read_file(request), timeout=15)
        image = await run_in_threadpool(ab32_firmware.parse_image, data)
    except TimeoutError:
        raise HTTPException(408, "上传固件超时，请重新选择文件。") from None
    except FirmwareError as error:
        raise HTTPException(422, str(error)) from None
    return await run_in_threadpool(_start, request, admin.username, mode, target, image)
