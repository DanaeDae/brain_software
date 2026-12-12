import time
from dataclasses import asdict
from ipaddress import IPv4Address

from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from eeg_backend.domain.acquisition_box import (
    SERIAL_PATTERN,
    DeviceStatus,
    DiagnosticOperation,
    PairInput,
    PairResult,
    ProbeTiming,
    ReadTiming,
    StatusInput,
)
from eeg_backend.domain.examination_configuration import DeviceInfo
from eeg_backend.domain.settings import AcquisitionBoxInfo
from eeg_backend.infrastructure.devices import ab32
from eeg_backend.infrastructure.persistence.models import AcquisitionBoxSettings, Device

STATUS_PROBE_BUDGET = 7.0


class PairingConflict(Exception):
    def __init__(self, message: str, *, reason: str = "conflict"):
        super().__init__(message)
        self.reason = reason


def pair_device(db: Session, values: PairInput, user_id: int, *, timing: ReadTiming) -> PairResult:
    db.rollback()
    with timing.measure():
        candidates = ab32.discover(values.ip_address, timing=timing)
        if not candidates:
            raise PairingConflict("设备已离线，请重新搜索。", reason="offline")
        observed = candidates[0]
        if (observed.serial_number, observed.udn) != (values.serial_number, values.udn):
            raise PairingConflict("设备标识已变化，请重新搜索。", reason="identity_changed")

    try:
        db.execute(text("BEGIN IMMEDIATE"))
        pairing = db.get(AcquisitionBoxSettings, 1, populate_existing=True)
        if pairing is None:
            raise SQLAlchemyError("Acquisition box singleton missing")
        matches = list(
            db.scalars(
                select(Device).where(
                    or_(
                        func.upper(Device.serial_number) == observed.serial_number,
                        Device.ab32_udn == observed.udn,
                    )
                )
            )
        )
        if len(matches) > 1:
            raise PairingConflict("设备标识对应多个档案，请核对设备档案。")
        device = matches[0] if matches else None
        ip = str(observed.ip_address)
        if device is not None:
            if device.disabled_at is not None:
                raise PairingConflict("该设备档案已停用。")
            if (
                device.device_type.casefold() != observed.device_type.casefold()
                or (device.serial_number or "").upper() != observed.serial_number
                or (device.ab32_udn is not None and device.ab32_udn != observed.udn)
            ):
                raise PairingConflict("设备标识与已登记档案不一致，请核对设备。")
        already_paired = device is not None and device.id == pairing.paired_device_id
        changed = device is None or (
            device.ip_address != ip
            or device.connection_port != observed.connection_port
            or device.ab32_udn != observed.udn
        )
        if (not already_paired or changed) and (
            pairing.paired_device_id != values.expected_paired_device_id
        ):
            raise PairingConflict("当前配对已变化，请重新打开采集盒设置后确认。")

        now = int(time.time())
        if device is None:
            device = Device(
                name=observed.name,
                device_type=observed.device_type,
                serial_number=observed.serial_number,
                channel_count=32,
                default_sample_rate=1000,
                created_at=now,
                updated_at=now,
            )
            db.add(device)
        if changed:
            device.ip_address = ip
            device.connection_port = observed.connection_port
            device.ab32_udn = observed.udn
            device.updated_at = now
        device.firmware_pairing_allowed = True
        db.flush()
        if not already_paired:
            pairing.paired_device_id = device.id
            pairing.paired_at = now
        if not already_paired or changed:
            pairing.updated_at = now
            pairing.updated_by = user_id
        result = PairResult(
            settings=AcquisitionBoxInfo.model_validate(pairing),
            device=DeviceInfo.model_validate(device),
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def read_battery(
    ip: IPv4Address, *, timing: ReadTiming, probe: ab32.DirectProbe | None = None,
) -> tuple[int | None, str | None]:
    try:
        with timing.measure():
            percentage = ab32.battery(ip, timing=timing, probe=probe)
    except ab32.DeviceNetworkError as error:
        return None, error.reason
    return percentage, "invalid_battery" if percentage is None else None


def probe_target(device: Device | None) -> tuple[IPv4Address, str, str] | None:
    if (
        device is None
        or device.disabled_at is not None
        or device.connection_port != 80
        or device.device_type.casefold() != "ab-32"
        or not device.serial_number
        or not SERIAL_PATTERN.fullmatch(device.serial_number)
        or not device.ab32_udn
        or not device.ip_address
    ):
        return None
    try:
        return IPv4Address(device.ip_address), device.serial_number.upper(), device.ab32_udn
    except ValueError:
        return None


def read_diagnostics(
    db: Session, operation: DiagnosticOperation, *, timing: ProbeTiming,
) -> tuple[int, dict]:
    pairing = db.get(AcquisitionBoxSettings, 1)
    device_id = pairing.paired_device_id if pairing else None
    device = db.get(Device, device_id) if device_id is not None else None
    target = probe_target(device)
    if device_id is None or target is None:
        raise PairingConflict("请先连接一台已验证的采集盒。")
    ip, serial, udn = target
    db.rollback()
    with timing.identity.measure():
        observed = ab32.discover(ip, timing=timing.identity)
        if not observed or (observed[0].serial_number, observed[0].udn) != (serial, udn):
            raise PairingConflict("采集盒身份未能确认，请重新连接。", reason="identity_changed")
    if operation == "description":
        return device_id, observed[0].model_dump(
            mode="json",
            include={"name", "device_type", "serial_number", "ip_address", "connection_port"},
        )
    read_timing = timing.battery if operation == "battery" else timing.diagnostic
    with read_timing.measure():
        return device_id, ab32.diagnostic_read(ip, operation, timing=read_timing)


def device_status(db: Session, values: StatusInput, *, diagnostics=None) -> DeviceStatus:
    started = time.monotonic()
    status = DeviceStatus()
    timing = ProbeTiming()
    ip = None

    def finish(reason: str, battery_reason: str | None = None) -> DeviceStatus:
        if diagnostics is not None:
            diagnostics.record(
                "acquisition_box_status", reason=reason, device_id=status.device_id,
                ip_address=str(ip) if ip is not None else None, battery_pct=status.battery_pct,
                battery_reason=battery_reason, elapsed_ms=int((time.monotonic() - started) * 1000),
                confirm_only=values.confirm_only, probe_id=values.probe_id,
                **asdict(timing),
            )
        return status

    pairing = db.get(AcquisitionBoxSettings, 1)
    if pairing is None:
        raise SQLAlchemyError("Acquisition box singleton missing")
    device_id = pairing.paired_device_id
    if device_id is None:
        return finish("not_paired")
    status.device_id = device_id
    target = probe_target(db.get(Device, device_id))
    if target is None:
        return finish("invalid_profile")
    ip, serial, udn = target
    db.rollback()
    # Count route selection and retries against one budget, leaving time for the response.
    probe = ab32.DirectProbe(ip, started + STATUS_PROBE_BUDGET, timing.route)

    try:
        with timing.identity.measure():
            observed = ab32.discover(ip, timing=timing.identity, probe=probe)
            identity_matches = bool(
                observed and (observed[0].serial_number, observed[0].udn) == (serial, udn)
            )
    except ab32.DeviceNetworkBusy as error:
        return finish(error.reason)
    except ab32.DeviceNetworkError as error:
        if (
            error.reason not in ab32.TRANSIENT_READ_FAILURES
            and error.reason not in {"interfaces_unavailable", "route_changed"}
        ):
            status.online = False
        return finish(error.reason)
    status.online = identity_matches
    if not identity_matches:
        return finish("identity_changed" if observed else "offline")
    status.online = None

    try:
        with timing.overview.measure():
            overview = ab32.diagnostic_read(ip, "overview", timing=timing.overview, probe=probe)
    except ab32.DeviceNetworkBusy as error:
        return finish(error.reason)
    except ab32.DeviceNetworkError as error:
        return finish(error.reason)
    board_connected = overview.get("board_connected")
    if type(board_connected) is not bool:
        return finish("invalid_device_state")
    status.board_connected = board_connected
    status.online = board_connected
    if values.confirm_only:
        return finish("success" if status.online else "offline")

    try:
        with timing.tcp_status.measure():
            tcp = ab32.diagnostic_read(ip, "tcp_status", timing=timing.tcp_status, probe=probe)
    except ab32.DeviceNetworkBusy as error:
        return finish(error.reason)
    except ab32.DeviceNetworkError as error:
        return finish(error.reason)
    tcp_connected = tcp.get("connected")
    if type(tcp_connected) not in (bool, int) or tcp_connected not in (0, 1):
        return finish("invalid_device_state")
    status.tcp_connected = bool(tcp_connected)

    if values.include_battery and status.online:
        status.battery_pct, battery_reason = read_battery(ip, timing=timing.battery, probe=probe)
        return finish("success", battery_reason=battery_reason)
    return finish("success" if status.online else "offline")
