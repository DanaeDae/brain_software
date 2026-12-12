"""Manage an impedance session while its viewer is connected."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from threading import Event, Thread
from time import monotonic
from typing import Literal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.application.acquisition import AcquisitionManager
from eeg_backend.application.acquisition_box import PairingConflict, probe_target
from eeg_backend.domain.acquisition import ACTIVE_STATES
from eeg_backend.domain.acquisition_box import ImpedanceResult
from eeg_backend.infrastructure.devices import ab32
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionBoxSettings,
    AcquisitionSession,
    Device,
)

WINDOW_TIMEOUT = 3.5
POLL_INTERVAL = 0.5
CLIENT_TIMEOUT = 8.0
logger = logging.getLogger(__name__)
Target = tuple[IPv4Address, str, str]
STOP_UNCONFIRMED = "未能确认阻抗激励已关闭，请检查采集盒后再试。"


class DeviceWindow(ImpedanceResult):
    excitation: Literal["on", "off"]
    streaming: bool
    adc_running: bool


def _paired_target(db: Session, expected_id: int) -> Target:
    pairing = db.get(AcquisitionBoxSettings, 1)
    if not pairing or pairing.paired_device_id != expected_id:
        raise PairingConflict("采集盒配对已变化，请重新连接后再检测。")
    target = probe_target(db.get(Device, expected_id))
    if target is None:
        raise PairingConflict("请先连接一台已验证的采集盒。")
    return target


def _window(ip: IPv4Address) -> DeviceWindow:
    try:
        return DeviceWindow.model_validate_json(ab32.read_control(ip, "/impedance"))
    except ValidationError:
        raise ab32.DeviceNetworkError("采集盒返回了无法识别的阻抗数据。") from None


def _set_excitation(ip: IPv4Address, *, enabled: bool) -> None:
    raw = ab32.read_control(ip, f"/excitation?on={int(enabled)}")
    try:
        state = json.loads(raw)
    except ValueError:
        state = None
    if not isinstance(state, dict) or state.get("excitation") != ("on" if enabled else "off"):
        raise ab32.DeviceNetworkError("采集盒未确认阻抗激励状态。")


class ExcitationUnconfirmed(ab32.DeviceNetworkError):
    pass


@dataclass
class SessionState:
    id: UUID
    owner_id: int
    device_id: int
    target: Target
    last_seen: float = field(default_factory=monotonic)
    stop: Event = field(default_factory=Event)
    done: Event = field(default_factory=Event)
    reading: ImpedanceResult | None = None
    error: PairingConflict | ab32.DeviceNetworkError | None = None


def _check_identity(target: Target) -> None:
    ip, serial, udn = target
    observed = ab32.discover(ip)
    if not observed or (observed[0].serial_number, observed[0].udn) != (serial, udn):
        raise PairingConflict("采集盒身份未能确认，请重新连接。")


class ImpedanceMonitor:
    def __init__(self, acquisition: AcquisitionManager, firmware_busy: Callable[[], bool]):
        self.acquisition = acquisition
        self.firmware_busy = firmware_busy
        self.current: SessionState | None = None

    def _check_idle(self, db: Session) -> None:
        active = db.scalar(
            select(AcquisitionSession.id).where(AcquisitionSession.state.in_(ACTIVE_STATES)).limit(1)
        )
        if active is not None or self.firmware_busy():
            raise PairingConflict("请结束采集或固件操作后再检测阻抗。")

    def _retry_stop(self, session: SessionState, db: Session) -> None:
        try:
            # Verify the original device before retrying a hardware command.
            self._check_idle(db)
            if _paired_target(db, session.device_id) != session.target:
                raise PairingConflict("采集盒配对已变化。")
            db.rollback()
            _check_identity(session.target)
            _set_excitation(session.target[0], enabled=False)
        except (PairingConflict, ab32.DeviceNetworkError) as error:
            raise ExcitationUnconfirmed(STOP_UNCONFIRMED) from error
        session.error = None

    def start(self, owner_id: int, session_id: UUID, device_id: int, db: Session) -> None:
        with self.acquisition.lock:
            self.acquisition.ensure_accepting_work()
            previous = self.current
            if previous is not None and not previous.done.is_set():
                if (previous.id, previous.owner_id, previous.device_id) == (
                    session_id, owner_id, device_id,
                ):
                    return
                raise PairingConflict("采集盒正在检测阻抗，请结束后再试。")
            self._check_idle(db)
            target = _paired_target(db, device_id)
            if previous is not None and isinstance(previous.error, ExcitationUnconfirmed):
                if (previous.owner_id, previous.target) != (owner_id, target):
                    raise ExcitationUnconfirmed(STOP_UNCONFIRMED)
                self._retry_stop(previous, db)
            if previous is not None and previous.id == session_id:
                raise PairingConflict("阻抗检测已结束，请重新检测。")
            session = SessionState(session_id, owner_id, device_id, target)
            self.current = session
            self.acquisition.impedance_in_progress.set()
            try:
                Thread(target=self._run, args=(session,), name="ab32-impedance").start()
            except RuntimeError:
                self.current = previous
                self.acquisition.impedance_in_progress.clear()
                raise

    def read(self, owner_id: int, session_id: UUID) -> ImpedanceResult | None:
        with self.acquisition.lock:
            current = self.current
            if current is None or (current.id, current.owner_id) != (session_id, owner_id):
                raise PairingConflict("阻抗检测已结束，请重新检测。")
            if current.error is not None:
                raise current.error
            if current.done.is_set() or current.stop.is_set():
                raise PairingConflict("阻抗检测已结束，请重新检测。")
            current.last_seen = monotonic()
            return current.reading

    def stop(self, owner_id: int, session_id: UUID, db: Session) -> None:
        with self.acquisition.lock:
            session = self.current
            if session is None or session.id != session_id:
                return
            if session.owner_id != owner_id:
                raise PairingConflict("阻抗检测已结束，请重新检测。")
            retry = session.done.is_set()
            session.stop.set()
        session.done.wait()
        with self.acquisition.lock:
            if isinstance(session.error, ExcitationUnconfirmed):
                if retry and self.current is session:
                    self._retry_stop(session, db)
                else:
                    raise session.error

    def shutdown(self) -> None:
        with self.acquisition.lock:
            session = self.current
            if session is None:
                return
            session.stop.set()
        session.done.wait()

    def _running(self, session: SessionState) -> bool:
        with self.acquisition.lock:
            return not session.stop.is_set() and monotonic() - session.last_seen < CLIENT_TIMEOUT

    def _run(self, session: SessionState) -> None:
        error = None
        try:
            self._monitor(session)
        except (PairingConflict, ab32.DeviceNetworkError) as failure:
            error = failure
        except Exception:
            logger.exception("Impedance monitor failed")
            error = ab32.DeviceNetworkError("阻抗检测未能完成，请重试。")
        finally:
            with self.acquisition.lock:
                session.error = error
                self.acquisition.impedance_in_progress.clear()
                session.done.set()

    def _monitor(self, session: SessionState) -> None:
        ip = session.target[0]
        _check_identity(session.target)
        baseline = _window(ip)
        if baseline.streaming or baseline.excitation == "on":
            raise PairingConflict("采集盒正在采集或检测阻抗，请结束后再试。")
        with Session(self.acquisition.engine) as db:
            if _paired_target(db, session.device_id) != session.target:
                raise PairingConflict("采集盒配对已变化，请重新连接后再检测。")
        if not self._running(session):
            return

        must_disable = True
        try:
            _set_excitation(ip, enabled=True)
            deadline = monotonic() + WINDOW_TIMEOUT
            previous = baseline.window_seq
            while self._running(session):
                with Session(self.acquisition.engine) as db:
                    if _paired_target(db, session.device_id) != session.target:
                        raise PairingConflict("采集盒配对已变化，请重新连接后再检测。")
                window = _window(ip)
                if window.streaming or window.excitation != "on":
                    raise ab32.DeviceNetworkError("检测期间采集盒状态已变化，请重新检测。")
                if (
                    window.window_seq > 0 and window.window_seq != previous and window.adc_running
                    and any(state != "NONE" for state in window.state)
                ):
                    with self.acquisition.lock:
                        session.reading = ImpedanceResult(
                            window_seq=window.window_seq, kohm=window.kohm, state=window.state,
                        )
                    previous = window.window_seq
                    deadline = monotonic() + WINDOW_TIMEOUT
                if monotonic() >= deadline:
                    raise ab32.DeviceNetworkError("采集盒未返回新的阻抗结果，请重新检测。")
                session.stop.wait(POLL_INTERVAL)
        except ab32.DeviceNetworkError as error:
            if error.reason == "impedance_simulation":
                must_disable = False
                raise PairingConflict(str(error)) from None
            raise
        finally:
            if must_disable:
                try:
                    _set_excitation(ip, enabled=False)
                except ab32.DeviceNetworkError as error:
                    raise ExcitationUnconfirmed(STOP_UNCONFIRMED) from error
