"""Application-owned acquisition sessions; views never own the worker."""

import hashlib
import json
import math
import multiprocessing as mp
import os
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from eeg_backend.acquisition.recording import (
    RecordingSummary,
    failed_partial_fingerprint,
    recover_recording,
    remember_recovery,
    was_recovered,
)
from eeg_backend.acquisition.worker import WorkerConfig, worker_main
from eeg_backend.application.acquisition_box import probe_target
from eeg_backend.application.acquisition_transitions import (
    PAUSE,
    PAUSE_FAILURE_ACTIONS,
    RESUME,
    apply_worker_state,
    complete_recording,
    fail_recording,
    request_stop,
)
from eeg_backend.application.audit import audit_event
from eeg_backend.application.examination_configuration import freeze_configuration
from eeg_backend.application.examination_numbers import allocate_examination_number
from eeg_backend.domain.acquisition import (
    ACTIVE_STATES,
    AcquisitionError,
    ChannelInputSettings,
    ChannelInputState,
    DeviceDescriptor,
    LiveEventSnapshot,
    LiveMarkerInput,
    Marker,
    PrepareSessionInput,
    SessionView,
)
from eeg_backend.infrastructure.persistence.database import is_sqlite_unique_violation
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionBoxSettings,
    AcquisitionSession,
    Device,
    EventDefinition,
    Examination,
    ExaminationEventMarker,
    IdentityConfiguration,
    Patient,
)
from eeg_backend.platform.windows.processes import start_without_console
from eeg_backend.runtime.diagnostics import capture_fault, elapsed_ms
from eeg_backend.runtime.product_specs import ProductProfile, product_profile

PREVIEW_BUFFER_BATCHES = 16
FULL_PRODUCT_PROFILE = product_profile("full")


def acquisition_diagnostic_id(session_id: str) -> str:
    return hashlib.sha256(f"eeg-acquisition-diagnostics:v1:{session_id}".encode()).hexdigest()[:32]


@dataclass
class LiveMarkerRequest:
    payload: LiveMarkerInput
    done: threading.Event = field(default_factory=threading.Event)
    marker: Marker | None = None


@dataclass
class ChannelInputRequest:
    settings: ChannelInputSettings
    done: threading.Event = field(default_factory=threading.Event)
    result: ChannelInputState | None = None


class AcquisitionManager:
    def __init__(
        self, engine, settings, worker_factory=None, *,
        diagnostics=None, audit=None, on_disk_error=None,
        profile: ProductProfile | None = FULL_PRODUCT_PROFILE,
    ):
        self.engine, self.settings = engine, settings
        self.root = settings.data_dir.resolve() / "records"
        self.ctx = mp.get_context("spawn")
        self.worker_factory = worker_factory or self.ctx.Process
        self.lock = threading.RLock()
        self.desktop_exit_pending = False
        self.impedance_in_progress = threading.Event()
        self.handles = {}
        self.capture_started: dict[str, float] = {}
        self.save_started: dict[str, float] = {}
        self.preview_batches: dict[str, deque[dict]] = {}
        self.fft_subscriptions = {}
        self.live_marker_requests: dict[str, dict[str, LiveMarkerRequest]] = {}
        self.recent_live_markers: dict[str, deque[Marker]] = {}
        self.pending_live_markers: dict[str, int] = {}
        self.channel_inputs: dict[str, ChannelInputState] = {}
        self.pending_channel_inputs: dict[str, ChannelInputRequest] = {}
        self.diagnostics = diagnostics
        self.audit = audit
        self.on_disk_error = on_disk_error
        self.profile = profile

    def _record(self, session_id, event_code, **fields):
        if self.diagnostics is not None:
            self.diagnostics.record(
                event_code, acquisition_diagnostic_id=acquisition_diagnostic_id(session_id),
                **fields,
            )

    def _record_failure(
        self, session_id, reason, save_result="unknown", *,
        endpoint=None, fault=None, exit_code=None,
    ):
        if reason == "disk_full" and self.on_disk_error is not None:
            self.on_disk_error()
        event = {
            "read_timeout": "acquisition_read_timeout",
            "buffer_overrun": "acquisition_buffer_overrun",
            "worker_exited": "acquisition_worker_exited",
            "save_failed": "acquisition_save_failed",
        }.get(reason, "acquisition_failed")
        self._record(
            session_id, event, reason=reason, endpoint=endpoint, save_result=save_result,
            fault=fault, exit_code=exit_code,
        )

    def _owned(self, db, user_id, session_id):
        row = db.get(AcquisitionSession, session_id)
        if row is None:
            raise AcquisitionError("not_found", "采集会话不存在", 404)
        if row.owner_id != user_id:
            raise AcquisitionError("forbidden", "无权访问该采集会话", 403)
        return row

    def get(self, user_id: int, session_id: str) -> SessionView:
        with Session(self.engine) as db:
            return SessionView.model_validate(self._owned(db, user_id, session_id))

    def active(self, user_id: int) -> SessionView | None:
        with Session(self.engine) as db:
            row = db.scalar(
                select(AcquisitionSession).where(
                    AcquisitionSession.owner_id == user_id,
                    AcquisitionSession.state.in_(ACTIVE_STATES),
                )
            )
            return SessionView.model_validate(row) if row else None

    def previews_after(self, session_id: str, last_sequence: int | None) -> tuple[dict, ...]:
        with self.lock:
            batches = self.preview_batches.get(session_id)
            if not batches:
                return ()
            if last_sequence is None:
                return (batches[-1],)
            return tuple(
                batch for batch in batches if batch["batch_sequence"] > last_sequence
            )

    def set_fft_subscription(self, session_id: str, subscriber: object, enabled: bool) -> None:
        with self.lock:
            subscription = self.fft_subscriptions.get(session_id)
            if subscription is None:
                return
            signal, subscribers = subscription
            if enabled:
                subscribers.add(subscriber)
            else:
                subscribers.discard(subscriber)
            # One byte, written under this lock and only read by the worker.
            # Forced worker shutdown cannot strand a shared synchronization lock.
            signal.value = int(bool(subscribers))

    def _validate_product(self, request: PrepareSessionInput) -> None:
        profile = self.profile
        if profile is None:
            raise AcquisitionError("product_unavailable", "产品规格暂不可用，请重启工作站", 503)
        if request.channel_count not in profile.channel_counts:
            raise AcquisitionError("product_channel_count", "当前产品规格不支持所选通道数", 422)
        filters = request.preview_filters
        if filters and any(
            cutoff is not None and not profile.minimum_cutoff <= cutoff <= profile.maximum_cutoff
            for cutoff in (filters.low_hz, filters.high_hz)
        ):
            raise AcquisitionError("product_bandpass_range", "截止频率超出当前产品规格的范围", 422)

    def ensure_accepting_work(self) -> None:
        # Call while holding the same lock used by the desktop shutdown coordinator.
        if self.desktop_exit_pending:
            raise AcquisitionError("desktop_shutting_down", "工作站正在退出，请稍候。")

    def prepare(self, user_id: int, request: PrepareSessionInput) -> SessionView:
        with self.lock:
            self.ensure_accepting_work()
            with Session(self.engine) as db:
                db.execute(text("BEGIN IMMEDIATE"))
                capture_options = {
                    **request.model_dump(include={
                        "duration_minutes", "channel_count", "source_type", "sample_rate_hz",
                        "gain", "reference", "custom_reference",
                    }),
                    "preview_filters": (
                        request.preview_filters.model_dump(exclude_none=True)
                        if request.preview_filters else None
                    ),
                }
                previous = db.scalar(
                    select(AcquisitionSession).where(
                        AcquisitionSession.owner_id == user_id,
                        AcquisitionSession.request_key == request.request_key,
                    )
                )
                if previous:
                    if (
                        previous.patient_id != request.patient_id
                        or request.device_id not in (None, previous.device_id)
                        or previous.source_type != request.source_type
                        or any(
                            (previous.snapshot or {}).get(key) != value
                            for key, value in capture_options.items()
                        )
                    ):
                        raise AcquisitionError("idempotency_conflict", "请求标识已用于其他检查配置")
                    return SessionView.model_validate(previous)
                if self.impedance_in_progress.is_set():
                    raise AcquisitionError("impedance_active", "请先结束阻抗检测再开始采集。", 409)
                self._validate_product(request)
                patient = db.get(Patient, request.patient_id)
                if patient is None or patient.deleted_at is not None:
                    raise AcquisitionError("patient_not_found", "患者不存在", 404)
                device = self._paired_ab32(db, request.device_id)
                ip, serial, udn = probe_target(device)
                adapter_config = {
                    **capture_options,
                    "device_ip": str(ip), "serial_number": serial, "udn": udn,
                }
                device_id = device.id
                row = AcquisitionSession(
                    id=str(uuid4()),
                    owner_id=user_id,
                    patient_id=request.patient_id,
                    device_id=device_id,
                    request_key=request.request_key,
                    snapshot=capture_options,
                    state="preparing",
                    created_at=int(time.time()),
                )
                db.add(row)
                try:
                    db.commit()
                except IntegrityError as error:
                    db.rollback()
                    if is_sqlite_unique_violation(error):
                        raise AcquisitionError(
                            "active_session_exists", "已有活动采集，请先停止或取消"
                        ) from None
                    raise
                session_id = row.id
            parent_command, child_command = self.ctx.Pipe()
            parent_events, child_events = self.ctx.Pipe()
            previews = self.ctx.Queue(PREVIEW_BUFFER_BATCHES)
            fft_enabled = self.ctx.RawValue("B", 0)
            process = self.worker_factory(
                target=worker_main,
                args=(
                    WorkerConfig(
                        session_id, self.root, adapter_config, os.getpid(), fft_enabled,
                        collect_diagnostics=self.diagnostics is not None,
                    ),
                    child_command,
                    child_events,
                    previews,
                ),
            )
            try:
                start_without_console(process)
                child_command.close()
                child_events.close()
                self.handles[session_id] = (process, parent_command, parent_events, previews)
                self.fft_subscriptions[session_id] = (fft_enabled, set())
                threading.Thread(
                    target=self._monitor, args=(session_id,), daemon=True,
                ).start()
                return self.get(user_id, session_id)
            except Exception as error:
                if process.pid is not None and process.is_alive():
                    parent_command.close()
                    process.join(2)
                    if process.is_alive():
                        process.terminate()
                        process.join(2)
                self.handles.pop(session_id, None)
                self.fft_subscriptions.pop(session_id, None)
                for connection in (parent_command, parent_events, child_command, child_events):
                    connection.close()
                previews.close()
                fault = capture_fault("start_worker", error)
                self._record(session_id, "device_prepare_failed", fault=fault)
                try:
                    self._fail(session_id, str(error))
                finally:
                    self._record(
                        session_id, "acquisition_ended", end_reason="unexpected_error",
                        save_result="failed", received_samples=0, saved_samples=0,
                        recording_finalized=False, index_committed=False,
                    )
                raise

    def _paired_ab32(self, db: Session, expected_id: int | None) -> Device:
        pairing = db.get(AcquisitionBoxSettings, 1)
        if pairing is None or pairing.paired_device_id is None:
            raise AcquisitionError("not_paired", "请先配对 AB-32 采集盒")
        if expected_id is not None and pairing.paired_device_id != expected_id:
            raise AcquisitionError("pairing_changed", "采集盒配对已变更，请重新开始采集")
        device = db.get(Device, pairing.paired_device_id)
        if probe_target(device) is None:
            raise AcquisitionError("invalid_device", "请重新验证并配对 AB-32 采集盒")
        return device

    def _check_ab32_identity(self, db: Session, device_id: int, descriptor: DeviceDescriptor):
        device = self._paired_ab32(db, device_id)
        ip, serial, udn = probe_target(device)
        reported = descriptor.device_identity
        if (str(ip), serial, udn) != (
            reported.get("ip_address"), reported.get("serial_number"), reported.get("udn"),
        ):
            raise AcquisitionError("pairing_changed", "采集盒地址或身份已变更，请重新开始采集")

    def _set_ready(self, session_id: str, payload: dict):
        descriptor = DeviceDescriptor.model_validate(payload)
        with self.lock, Session(self.engine) as db:
            row = db.get(AcquisitionSession, session_id)
            if row.state != "preparing":
                return
            if descriptor.source_type != "ab32_test" or descriptor.source_type != row.source_type:
                raise AcquisitionError("adapter_changed", "采集来源和设备不匹配")
            self._check_ab32_identity(db, row.device_id, descriptor)
            if (
                descriptor.sample_rate_hz != row.snapshot["sample_rate_hz"]
                or len(descriptor.channels) != row.snapshot["channel_count"]
            ):
                raise AcquisitionError("configuration_changed", "设备回报的采集配置与请求不符")
            frozen = freeze_configuration(
                db, row.patient_id, row.device_id, len(descriptor.channels),
                descriptor.sample_rate_hz, commit=False,
            )
            if frozen.device_snapshot.device_type.casefold() != "ab-32":
                raise AcquisitionError("adapter_changed", "设备类型已变更，请重新准备采集")
            row.snapshot = {**frozen.model_dump(), **row.snapshot}
            row.descriptor = descriptor.model_dump()
            row.state = "ready"
            db.commit()
        self._record(session_id, "device_prepared")

    def _fail(self, session_id, message, *, empty_timeout=False, cleanup_warning=None):
        with Session(self.engine) as db:
            row = db.get(AcquisitionSession, session_id)
            fail_recording(
                row, message, empty_timeout=empty_timeout,
                cleanup_warning=cleanup_warning, clock=time.time,
            )
            db.commit()
        audit_event(self.audit, "acquisition.save", "acquisition", session_id,
                    result="failed", operation_id=session_id)

    def _complete(self, session_id, summary: RecordingSummary, cleanup_warning=None):
        if (
            summary.session_id != session_id
            or summary.path.resolve() != (self.root / session_id).resolve()
        ):
            raise ValueError("记录与采集会话不匹配")
        with Session(self.engine) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            row = db.get(AcquisitionSession, session_id)
            descriptor = DeviceDescriptor.model_validate(row.descriptor)
            if not summary.source_type == descriptor.source_type == row.source_type:
                raise ValueError("记录来源与采集会话不匹配")
            existing = db.scalar(
                select(Examination).where(Examination.acquisition_session_id == session_id)
            )
            if existing is None:
                frozen = row.snapshot
                record = Examination(
                    examination_uid=row.examination_uid or str(uuid4()),
                    origin_node_uid=row.origin_node_uid,
                    acquisition_session_id=session_id,
                    source_type=descriptor.source_type,
                    patient_id=row.patient_id,
                    device_id=row.device_id,
                    device_snapshot=frozen["device_snapshot"],
                    device_name=frozen["device_snapshot"]["name"],
                    eeg_number=row.examination_code or (
                        f"AB32-TEST-{session_id}" if descriptor.source_type == "ab32_test"
                        else f"SIM-{session_id}"
                    ),
                    recorded_at=row.started_at or row.created_at,
                    duration_seconds=max(1, math.ceil(summary.duration_seconds)),
                    channel_count=len(descriptor.channels),
                    sample_rate=descriptor.sample_rate_hz,
                    filename=f"{row.examination_code or session_id}.eegrecord.zip",
                    storage_key=session_id,
                    size_bytes=summary.size_bytes,
                )
                db.add(record)
                db.flush()
                with (summary.path / "events.jsonl").open(encoding="utf-8") as stream:
                    for line in stream:
                        entry = json.loads(line)
                        if entry.get("type") != "marker" or not entry.get("event"):
                            continue
                        marker = Marker.model_validate(entry)
                        event = marker.event
                        sample = marker.sample_index
                        if event is None or marker.requested_at is None:
                            raise ValueError("采集标记缺少事件信息")
                        if sample is None or not 0 <= sample < summary.sample_count:
                            raise ValueError("采集标记位置超出原始记录范围")
                        db.add(ExaminationEventMarker(
                            marker_uid=event.marker_uid,
                            examination_uid=record.examination_uid,
                            event_uid=event.event_uid,
                            sample_index=sample,
                            event_name_snapshot=event.name,
                            event_code_snapshot=event.code,
                            event_color_snapshot=event.color,
                            creation_payload_hash=hashlib.sha256(event.model_dump_json().encode()).hexdigest(),
                            created_by=row.owner_id,
                            created_at=int(marker.requested_at),
                        ))
            complete_recording(
                row, summary.sample_count, cleanup_warning=cleanup_warning, clock=time.time,
            )
            db.commit()
        self._record(session_id, "acquisition_saved", save_result="saved")
        audit_event(self.audit, "acquisition.save", "acquisition", session_id,
                    operation_id=session_id, event_id=f"save:{session_id}")

    def _monitor(self, session_id):
        process, commands, events, previews = self.handles[session_id]
        terminal = False
        prepare_deadline = time.monotonic() + 30
        cleanup_warning = None
        monitor_error = None
        end = {"end_reason": "unexpected_error", "save_result": "unknown"}

        def capture_save_time():
            with self.lock:
                started = self.save_started.pop(session_id, None)
            if started is not None:
                end["save_ms"] = elapsed_ms(started)

        try:
            while not terminal:
                while True:
                    try:
                        preview = previews.get_nowait()
                    except queue.Empty:
                        break
                    with self.lock:
                        batches = self.preview_batches.get(session_id)
                        if batches is None:
                            batches = self.preview_batches[session_id] = deque(
                                maxlen=PREVIEW_BUFFER_BATCHES,
                            )
                        if "window" in preview:
                            # A complete window supersedes every earlier filtered frame.
                            batches.clear()
                        batches.append(preview)
                if events.poll(0.025):
                    try:
                        event = events.recv()
                    except EOFError as error:
                        end["end_reason"] = "worker_exited"
                        self._record_failure(
                            session_id, "worker_exited", exit_code=process.exitcode,
                            fault=capture_fault("monitor_worker", error),
                        )
                        monitor_error = "采集进程异常退出"
                        break
                    kind = event["type"]
                    cleanup_warning = event.get("cleanup_warning", cleanup_warning)
                    if kind == "ready":
                        self._set_ready(session_id, event["descriptor"])
                        prepare_deadline = None
                    elif kind == "first_sample":
                        with self.lock:
                            started = self.capture_started.pop(session_id, None)
                        if started is not None:
                            end["first_sample_ms"] = elapsed_ms(started)
                            self._record(
                                session_id, "acquisition_first_sample",
                                elapsed_ms=end["first_sample_ms"],
                            )
                    elif kind == "completed":
                        summary = RecordingSummary.model_validate(event["summary"])
                        end.update(
                            received_samples=event.get("received_samples", summary.sample_count),
                            saved_samples=summary.sample_count,
                            device_missing_samples=event.get("device_missing_samples"),
                            preview_skipped_batches=event.get("preview_skipped_batches"),
                            recording_finalized=True, index_committed=False,
                        )
                        try:
                            self._complete(session_id, summary, cleanup_warning)
                        except Exception as error:
                            end.update(end_reason="save_failed", save_result="failed")
                            capture_save_time()
                            self._record(
                                session_id, "acquisition_save_failed", **end,
                                fault=capture_fault("index_recording", error),
                            )
                            raise
                        end.update(save_result="saved", index_committed=True)
                        capture_save_time()
                        terminal = True
                    elif kind == "marker":
                        marker = Marker.model_validate(event["marker"])
                        with self.lock:
                            request = self.live_marker_requests[session_id][marker.event.marker_uid]
                            request.marker = marker
                            recent = self.recent_live_markers.get(session_id)
                            if recent is None:
                                recent = self.recent_live_markers[session_id] = deque(maxlen=512)
                            recent.append(marker)
                            self.pending_live_markers[session_id] -= 1
                            request.done.set()
                    elif kind == "markers_unlocated":
                        with self.lock:
                            for uid in event["uids"]:
                                request = self.live_marker_requests[session_id][uid]
                                self.pending_live_markers[session_id] -= 1
                                request.done.set()
                    elif kind == "preview_filter_failed":
                        self._record(session_id, "preview_filter_failed")
                    elif kind == "channel_inputs":
                        with self.lock:
                            inputs = self.pending_channel_inputs.pop(session_id)
                            current = self.channel_inputs[session_id]
                            inputs.result = ChannelInputState(
                                input_types=(inputs.settings.input_types if event["confirmed"]
                                             else current.input_types),
                                confirmed=event["confirmed"],
                            )
                            self.channel_inputs[session_id] = inputs.result
                            inputs.done.set()
                    elif kind in {"paused", "resumed"}:
                        with self.lock, Session(self.engine) as db:
                            row = db.get(AcquisitionSession, session_id)
                            transition = PAUSE if kind == "paused" else RESUME
                            transition.acknowledge(row, event)
                            db.commit()
                    elif kind == "failed":
                        fault = event.get("fault")
                        reason = event.get("diagnostic_reason")
                        save_result = event.get("save_result", "unknown")
                        end.update(
                            end_reason=reason or "unexpected_error", save_result=save_result,
                            received_samples=event.get("received_samples"),
                            saved_samples=event.get("saved_samples"),
                            device_missing_samples=event.get("device_missing_samples"),
                            preview_skipped_batches=event.get("preview_skipped_batches"),
                            recording_finalized=False, index_committed=False,
                        )
                        if prepare_deadline is not None:
                            self._record(session_id, "device_prepare_failed", fault=fault)
                        empty_timeout = event.get("empty_timeout", False)
                        if empty_timeout:
                            end["fault"] = fault
                        else:
                            self._record_failure(
                                session_id, reason, save_result,
                                endpoint=event.get("endpoint"), fault=fault,
                            )
                        self._fail(
                            session_id, event["error"]["message"],
                            empty_timeout=empty_timeout, cleanup_warning=cleanup_warning,
                        )
                        capture_save_time()
                        terminal = True
                    elif kind in {"recording", "stopping", "cancelled"}:
                        timed_out_at = event.get("timed_out_at") if kind == "stopping" else None
                        if kind == "stopping":
                            if self.diagnostics is not None:
                                with self.lock:
                                    self.save_started.setdefault(session_id, time.monotonic())
                            end["end_reason"] = event.get(
                                "end_reason", "read_timeout" if timed_out_at else "manual_stop",
                            )
                            if end["end_reason"] in PAUSE_FAILURE_ACTIONS:
                                end["fault"] = event.get("fault")
                        elif kind == "cancelled":
                            end = {
                                "end_reason": "cancelled",
                                "received_samples": 0, "saved_samples": 0,
                                "recording_finalized": False, "index_committed": False,
                            }
                        with self.lock, Session(self.engine) as db:
                            row = db.get(AcquisitionSession, session_id)
                            apply_worker_state(
                                row, kind, timed_out_at=timed_out_at, end_reason=end["end_reason"],
                                cleanup_warning=cleanup_warning, clock=time.time,
                            )
                            db.commit()
                        if kind == "recording":
                            self._record(session_id, "acquisition_started")
                        elif timed_out_at is not None:
                            self._record_failure(
                                session_id, "read_timeout", fault=capture_fault("read_samples"),
                            )
                        elif kind == "stopping" and end["end_reason"] == "pause_failed":
                            self._record_failure(
                                session_id, "pause_failed",
                                endpoint=event.get("endpoint"), fault=event.get("fault"),
                            )
                        terminal = kind == "cancelled"
                elif not process.is_alive():
                    end["end_reason"] = "worker_exited"
                    self._record_failure(
                        session_id, "worker_exited", exit_code=process.exitcode,
                        fault=capture_fault("monitor_worker"),
                    )
                    raise RuntimeError("采集进程异常退出")
                elif prepare_deadline is not None and time.monotonic() >= prepare_deadline:
                    end["end_reason"] = "prepare_timeout"
                    raise AcquisitionError("prepare_timeout", "AB-32 准备超时")
        except Exception as error:
            monitor_error = str(error)
            if end["end_reason"] not in {"worker_exited", "save_failed"}:
                fault = capture_fault(
                    "prepare_device" if prepare_deadline is not None else "monitor_worker", error,
                )
                end.update(end_reason=end["end_reason"] if prepare_deadline else "unexpected_error",
                           fault=fault)
                if prepare_deadline is None:
                    self._record_failure(session_id, None, fault=fault)
        finally:
            capture_save_time()
            if prepare_deadline is not None and not terminal:
                self._record(session_id, "device_prepare_failed", fault=end.get("fault"))
            commands.close()
            process.join(10)
            forced_stop = process.is_alive()
            if process.is_alive():
                process.terminate()
                process.join(3)
            if cleanup_warning or forced_stop or process.exitcode != 0:
                self._record(session_id, "acquisition_device_cleanup_failed")
            elif not process.is_alive():
                self._record(session_id, "device_released")
            events.close()
            previews.close()
            try:
                if monitor_error is not None:
                    self._fail(session_id, monitor_error)
            finally:
                self._record(session_id, "acquisition_ended", exit_code=process.exitcode, **end)
                with self.lock:
                    self.preview_batches.pop(session_id, None)
                    self.fft_subscriptions.pop(session_id, None)
                    self.handles.pop(session_id, None)
                    self.capture_started.pop(session_id, None)
                    self.save_started.pop(session_id, None)
                    self.recent_live_markers.pop(session_id, None)
                    self.pending_live_markers.pop(session_id, None)
                    for request in self.live_marker_requests.pop(session_id, {}).values():
                        request.done.set()
                    self.channel_inputs.pop(session_id, None)
                    inputs = self.pending_channel_inputs.pop(session_id, None)
                    if inputs is not None:
                        inputs.done.set()

    def _wait(self, user_id, session_id, states, *, pause_revision=None):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            view = self.get(user_id, session_id)
            if view.state in states:
                return view
            if view.state in {"failed", "interrupted"}:
                message = (view.error or {}).get("message") or "采集中断，请检查采集盒连接。"
                raise AcquisitionError("acquisition_failed", message)
            if pause_revision is not None and view.pause_revision >= pause_revision:
                return view  # Another request may already have advanced beyond the target state.
            time.sleep(0.025)
        raise AcquisitionError("operation_timeout", "采集操作超时，请检查会话状态", 503)

    def start(self, user_id: int, session_id: str) -> SessionView:
        with self.lock, Session(self.engine) as db:
            self.ensure_accepting_work()
            db.execute(text("BEGIN IMMEDIATE"))
            row = self._owned(db, user_id, session_id)
            if row.source_type != "ab32_test":
                raise AcquisitionError("unsupported_source", "请选择已连接的采集盒开始采集")
            if row.state == "recording":
                return SessionView.model_validate(row)
            if row.state != "ready":
                raise AcquisitionError("invalid_state", "当前状态不能开始记录")
            if row.started_at is None:
                try:
                    self._check_ab32_identity(
                        db, row.device_id, DeviceDescriptor.model_validate(row.descriptor),
                    )
                except AcquisitionError:
                    db.rollback()
                    self.stop(user_id, session_id)
                    raise
                started_at = int(time.time())
                if row.examination_code is None:
                    row.examination_code = allocate_examination_number(db, started_at)
                row.examination_uid = row.examination_uid or str(uuid4())
                if row.origin_node_uid is None:
                    row.origin_node_uid = db.get(IdentityConfiguration, 1).node_uid
                row.started_at = started_at
                row.snapshot = {
                    **row.snapshot,
                    "examination_code": row.examination_code,
                    "examination_uid": row.examination_uid,
                }
                db.commit()
                minutes = row.snapshot.get("duration_minutes")
                if self.diagnostics is not None:
                    self.capture_started[session_id] = time.monotonic()
                self.handles[session_id][1].send({
                    "type": "start", "snapshot": row.snapshot,
                    "duration_seconds": minutes * 60 if minutes is not None else None,
                })
        return self._wait(user_id, session_id, {"recording", "stopping", "completed", "cancelled"})

    def _paused_channel_inputs(self, row: AcquisitionSession) -> ChannelInputState:
        if row.state != "paused" or row.id not in self.handles:
            raise AcquisitionError("invalid_state", "请在采集完全暂停后打开硬件设置。")
        current = self.channel_inputs.get(row.id)
        if current is None:
            current = ChannelInputState(input_types=["normal"] * row.snapshot["channel_count"])
        return current

    def get_channel_inputs(self, user_id: int, session_id: str) -> ChannelInputState:
        with self.lock, Session(self.engine) as db:
            current = self._paused_channel_inputs(self._owned(db, user_id, session_id))
            if session_id in self.pending_channel_inputs:
                return current.model_copy(update={"confirmed": False})
            return current

    def set_channel_inputs(
        self, user_id: int, session_id: str, settings: ChannelInputSettings,
    ) -> ChannelInputState:
        with self.lock, Session(self.engine) as db:
            row = self._owned(db, user_id, session_id)
            current = self._paused_channel_inputs(row)
            if session_id in self.pending_channel_inputs:
                raise AcquisitionError("configuration_pending", "硬件设置正在发送，请稍候。")
            if len(settings.input_types) != len(current.input_types):
                raise AcquisitionError(
                    "invalid_channel_count", "设置的通道数与本次采集不一致。", 422,
                )
            changes = {
                index: value for index, value in enumerate(settings.input_types)
                if not current.confirmed or value != current.input_types[index]
            }
            if not changes:
                return current
            self._check_ab32_identity(
                db, row.device_id, DeviceDescriptor.model_validate(row.descriptor),
            )
            pending = ChannelInputRequest(settings)
            try:
                self.handles[session_id][1].send({"type": "channel_inputs", "changes": changes})
            except (OSError, EOFError):
                raise AcquisitionError("worker_unavailable", "采集进程不可用。") from None
            self.channel_inputs[session_id] = current
            self.pending_channel_inputs[session_id] = pending

        if not pending.done.wait(12) or pending.result is None or not pending.result.confirmed:
            raise AcquisitionError(
                "configuration_unconfirmed", "硬件设置未确认，请检查连接后重新发送。",
            )
        return pending.result

    def set_paused(
        self, user_id: int, session_id: str, *, paused: bool, allow_test_input: bool = False,
    ) -> SessionView:
        transition = PAUSE if paused else RESUME
        with self.lock, Session(self.engine) as db:
            row = self._owned(db, user_id, session_id)
            intent = transition.intent(row.state)
            if intent == "done":
                return SessionView.model_validate(row)
            if intent == "send":
                if not paused:
                    inputs = self.channel_inputs.get(session_id)
                    if session_id in self.pending_channel_inputs or (
                        inputs is not None and not inputs.confirmed
                    ):
                        raise AcquisitionError(
                            "configuration_unconfirmed", "请确认硬件设置后再继续采集。",
                        )
                    if inputs and "test" in inputs.input_types and not allow_test_input:
                        raise AcquisitionError(
                            "debug_mode_required", "请开启暗门调试模式后继续测试采集。", 403,
                        )
                    self._check_ab32_identity(
                        db, row.device_id, DeviceDescriptor.model_validate(row.descriptor),
                    )
                handle = self.handles.get(session_id)
                if handle is None:
                    raise AcquisitionError("worker_unavailable", "采集进程不可用，请重新启动服务")
                transition.start(row)
                db.commit()
                try:
                    handle[1].send({"type": transition.command})
                except (BrokenPipeError, EOFError) as cause:
                    raise AcquisitionError("worker_unavailable", "采集进程不可用") from cause
            confirmation = row.pause_revision + 1
        view = self._wait(user_id, session_id, transition.wait_states, pause_revision=confirmation)
        return transition.result(view)

    def stop(self, user_id: int, session_id: str) -> SessionView:
        with self.lock, Session(self.engine) as db:
            row = self._owned(db, user_id, session_id)
            if request_stop(row):
                db.commit()
                handle = self.handles.get(session_id)
                if handle is None:
                    raise AcquisitionError("worker_unavailable", "采集进程不可用，请重新启动服务")
                if row.started_at is not None and self.diagnostics is not None:
                    self.save_started.setdefault(session_id, time.monotonic())
                try:
                    handle[1].send({"type": "stop"})
                except (BrokenPipeError, EOFError):
                    # Automatic finalization can close the command pipe first.
                    pass
            return SessionView.model_validate(row)

    def marker(self, user_id: int, session_id: str, value: float) -> None:
        with self.lock:
            if self.get(user_id, session_id).state != "recording":
                raise AcquisitionError("invalid_state", "仅记录时可以插入标记")
            self.handles[session_id][1].send(
                {"type": "marker", "value": value, "requested_at": time.time()}
            )

    def mark_event(self, user_id: int, session_id: str, values: LiveMarkerInput) -> Marker:
        with self.lock, Session(self.engine) as db:
            session = self._owned(db, user_id, session_id)
            requests = self.live_marker_requests.get(session_id, {})
            request = requests.get(values.marker_uid)
            if request is not None:
                if request.payload != values:
                    raise AcquisitionError("marker_conflict", "标记请求已更改")
            else:
                if session.state != "recording" or session_id not in self.handles:
                    raise AcquisitionError("invalid_state", "仅记录时可以插入标记")
                event = db.get(EventDefinition, values.event_uid)
                if (
                    event is None or event.deleted_at is not None
                    or event.version != values.event_version
                ):
                    raise AcquisitionError("event_changed", "事件定义已更改，请重新选择事件")
                if db.get(ExaminationEventMarker, values.marker_uid) is not None:
                    raise AcquisitionError("marker_conflict", "标记请求已存在")
                request = LiveMarkerRequest(values)
                pending = self.live_marker_requests.setdefault(session_id, requests)
                waiting = self.pending_live_markers.get(session_id, 0)
                if waiting >= 8:
                    raise AcquisitionError("marker_queue_full", "标记正在处理，请稍后再试", 429)
                if len(pending) >= 10_000:
                    raise AcquisitionError("marker_limit", "本次采集标记数量已达上限")
                snapshot = LiveEventSnapshot(
                    **values.model_dump(), name=event.name, code=event.code, color=event.color,
                )
                timestamp = time.time()
                try:
                    self.handles[session_id][1].send({
                        "type": "marker", "value": len(pending) + 1,
                        "requested_at": timestamp, "event": snapshot.model_dump(),
                    })
                except (OSError, EOFError):
                    raise AcquisitionError(
                        "marker_unavailable", "采集已结束或标记暂不可用",
                    ) from None
                pending[values.marker_uid] = request
                self.pending_live_markers[session_id] = waiting + 1
        if not request.done.wait(4):
            raise AcquisitionError(
                "marker_unconfirmed", "标记位置尚未确认，请查看波形上的标记", 503,
            )
        if request.marker is None:
            raise AcquisitionError("marker_unlocated", "标记未能定位到采集样本")
        return request.marker

    def live_markers(self, session_id: str) -> tuple[Marker, ...]:
        with self.lock:
            return tuple(self.recent_live_markers.get(session_id, ()))

    def recover(self) -> None:
        with Session(self.engine) as db:
            pending = [
                (r.id, r.owner_id, r.state)
                for r in db.scalars(
                    select(AcquisitionSession).where(
                        AcquisitionSession.state.in_((*ACTIVE_STATES, "failed"))
                    )
                )
            ]
        for session_id, _, original_state in pending:
            if session_id in self.handles:
                continue
            valid_sample_count = 0
            fingerprint = None
            try:
                path = self.root / session_id
                if not path.is_dir():
                    path = self.root / f"{session_id}.partial"
                if path.is_dir():
                    if (
                        original_state == "failed"
                        and path.suffix == ".partial"
                        and path.parent == self.root
                    ):
                        fingerprint = failed_partial_fingerprint(path)
                        if fingerprint is not None and was_recovered(path, fingerprint):
                            continue
                    result = recover_recording(path)
                    valid_sample_count = result.valid_sample_count
                    if result.summary is not None:
                        self._complete(session_id, result.summary)
                        self._record(
                            session_id, "acquisition_recovered", save_result="saved",
                            saved_samples=valid_sample_count,
                            recording_finalized=True, index_committed=True,
                            end_reason="service_interrupted",
                        )
                        continue
                    if fingerprint is not None:
                        remember_recovery(path, fingerprint)
            except (OSError, ValueError, KeyError):
                pass
            if original_state == "failed":
                if valid_sample_count:
                    self._record(
                        session_id, "acquisition_recovered", save_result="partial",
                        saved_samples=valid_sample_count, end_reason="service_interrupted",
                    )
                continue  # Only a validated completed directory can repair a terminal failure.
            with Session(self.engine) as db:
                row = db.get(AcquisitionSession, session_id)
                row.state = "interrupted"
                row.sample_count = valid_sample_count
                row.error = {"code": "service_interrupted", "message": "服务重启，记录未自动续采"}
                row.ended_at = int(time.time())
                db.commit()
            outcome = "partial" if valid_sample_count else "unknown"
            self._record(
                session_id, "acquisition_recovered", save_result=outcome,
                saved_samples=valid_sample_count, end_reason="service_interrupted",
            )

    def shutdown(self) -> None:
        if self.desktop_exit_pending and not self.handles:
            return  # The desktop coordinator has already waited for every acquisition worker.
        with Session(self.engine) as db:
            active = [
                (r.owner_id, r.id)
                for r in db.scalars(
                    select(AcquisitionSession).where(AcquisitionSession.state.in_(ACTIVE_STATES))
                )
            ]
        for owner_id, session_id in active:
            try:
                self.stop(owner_id, session_id)
            except AcquisitionError:
                pass
        for handle in list(self.handles.values()):
            handle[0].join(15)
