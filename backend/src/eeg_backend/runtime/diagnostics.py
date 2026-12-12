"""Bounded, structured desktop diagnostics with one writer per source."""

import json
import re
import stat
import threading
from collections import deque
from datetime import datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path
from time import monotonic
from typing import get_args

from eeg_backend.domain.acquisition_box import ConnectionState, DiagnosticOperation, TimeoutPhase
from eeg_backend.runtime.diagnostic_build import sanitize_build

SEGMENT_BYTES = 8 * 1024 * 1024
SOURCE_BYTES = 32 * 1024 * 1024
BOX_PROBE_LOG_INTERVAL_SECONDS = 3600
LOG_FILE = re.compile(r"(client|backend)-(\d{4}-\d{2}-\d{2})-(\d{6})\.jsonl")
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.+-]+)?")
EVENTS = {
    "client_started": ("client", "info", "客户端开始启动"),
    "backend_spawned": ("client", "info", "已启动本地服务进程"),
    "backend_connected": ("client", "info", "本地服务已连接"),
    "backend_spawn_failed": ("client", "error", "无法启动本地服务进程"),
    "backend_connect_failed": ("client", "error", "本地服务未能就绪"),
    "backend_exited": ("client", "error", "本地服务进程异常退出"),
    "backend_stopped": ("client", "info", "本地服务进程已停止"),
    "backend_force_stopped": ("client", "warning", "操作员直接退出，本地服务已终止"),
    "client_start_failed": ("client", "error", "客户端启动失败"),
    "client_stopped": ("client", "info", "客户端退出"),
    "window_load_failed": ("client", "error", "工作站页面加载失败"),
    "renderer_exited": ("client", "error", "工作站页面进程异常退出"),
    "client_resources": ("client", "info", "客户端资源占用"),
    "backend_starting": ("backend", "info", "本地服务正在启动"),
    "backend_ready": ("backend", "info", "本地服务已就绪"),
    "backend_start_failed": ("backend", "error", "本地服务启动失败"),
    "backend_shutdown": ("backend", "info", "本地服务退出"),
    "backend_resources": ("backend", "info", "本地服务资源占用"),
    "device_prepared": ("backend", "info", "采集设备已就绪"),
    "device_prepare_failed": ("backend", "error", "采集设备准备失败"),
    "device_released": ("backend", "info", "采集设备已释放"),
    "preview_filter_failed": ("backend", "warning", "采集预览滤波失败"),
    "acquisition_device_cleanup_failed": ("backend", "warning", "采集盒清理未确认"),
    "acquisition_box_search": ("backend", "info", "采集盒搜索结果"),
    "acquisition_box_pairing": ("backend", "info", "采集盒连接登记结果"),
    "acquisition_box_unpair": ("backend", "info", "采集盒忽略结果"),
    "acquisition_box_status": ("backend", "info", "采集盒状态探测结果"),
    "acquisition_box_battery_diagnostic": ("backend", "info", "采集盒手动电量诊断结果"),
    "acquisition_box_diagnostic": ("backend", "info", "采集盒手动诊断结果"),
    "acquisition_box_connection": ("backend", "info", "采集盒界面连接状态变化"),
    "acquisition_started": ("backend", "info", "采集开始"),
    "acquisition_first_sample": ("backend", "info", "已收到首个有效采集样本"),
    "acquisition_read_timeout": ("backend", "error", "设备读取超时"),
    "acquisition_buffer_overrun": ("backend", "error", "采集缓冲区溢出"),
    "acquisition_worker_exited": ("backend", "error", "采集进程异常退出"),
    "acquisition_failed": ("backend", "error", "采集失败"),
    "acquisition_saved": ("backend", "info", "采集记录已保存"),
    "acquisition_save_failed": ("backend", "error", "采集记录保存失败"),
    "acquisition_recovered": ("backend", "warning", "已处理上次未完成的采集"),
    "acquisition_ended": ("backend", "info", "采集会话已结束"),
    "playback_loaded": ("backend", "info", "回放记录已加载"),
    "playback_failed": ("backend", "error", "回放记录加载失败"),
    "export_completed": ("backend", "info", "记录导出完成"),
    "export_failed": ("backend", "error", "记录导出失败"),
    "export_cancelled": ("backend", "info", "记录导出已取消"),
    "browser_performance": ("backend", "info", "页面性能记录"),
    "backend_events_dropped": ("backend", "warning", "部分后端日志未写入"),
    "client_events_dropped": ("client", "warning", "部分客户端日志未写入"),
}
STAGES = {"instance_lock", "frontend", "port", "database", "accounts", "server"}
OUTCOMES = {"saved", "partial", "failed", "unknown"}
CAPTURE_REASONS = {
    "connection_failed", "configuration_failed", "device_busy", "identity_changed",
    "stream_disconnected", "read_timeout", "buffer_overrun", "save_failed", "disk_full",
    "worker_exited", "pause_failed",
}
CAPTURE_ENDPOINTS = {
    "GET /description.xml", "GET /tcp", "POST /tcp", "DELETE /tcp", "GET /all",
    "POST /command", "GET /stream/start", "GET /stream/stop", "GET /excitation?on=0",
}
CAPTURE_STAGES = {
    "prepare_device", "start_worker", "start_stream", "read_samples", "write_samples",
    "stop_stream", "finalize_recording", "index_recording", "monitor_worker",
}
CAPTURE_END_REASONS = CAPTURE_REASONS | {
    "manual_stop", "duration_elapsed", "cancelled", "service_interrupted", "prepare_timeout",
    "unexpected_error", "resume_failed",
}
CAPTURE_FAULT_EVENTS = {
    "device_prepare_failed", "acquisition_failed", "acquisition_read_timeout",
    "acquisition_buffer_overrun", "acquisition_worker_exited", "acquisition_save_failed",
    "acquisition_ended",
}
CAPTURE_SUMMARY_EVENTS = {"acquisition_ended", "acquisition_recovered", "acquisition_save_failed"}
SOURCE_FILE = re.compile(r"eeg_backend(?:/[a-zA-Z0-9_]+)+\.py")
PYTHON_NAME = re.compile(r"(?:[a-zA-Z_][a-zA-Z0-9_]{0,79}|<lambda>)")
BOX_REASONS = {
    "success", "no_devices", "not_paired", "invalid_profile", "offline", "identity_changed",
    "off_link", "busy", "network_error", "interfaces_unavailable", "no_private_interfaces",
    "discovery_send_failed", "timeout", "http_read_failed", "http_invalid_response",
    "response_too_large", "invalid_description", "unrecognized_device", "invalid_battery",
    "invalid_device_state",
    "route_changed",
    "device_command_rejected",
    "database_error", "conflict",
}
BOX_PROBE_EVENTS = {
    "acquisition_box_status", "acquisition_box_battery_diagnostic",
    "acquisition_box_diagnostic",
}
BOX_EVENTS = BOX_PROBE_EVENTS | {
    "acquisition_box_search", "acquisition_box_pairing", "acquisition_box_unpair",
    "acquisition_box_connection",
}
BOX_TIMING_EVENTS = BOX_PROBE_EVENTS | {"acquisition_box_pairing"}
FINAL_EVENTS = {
    "acquisition_saved", "acquisition_ended", "backend_shutdown",
    "export_completed", "export_cancelled",
}
LAUNCH_TIMINGS = {
    "backend_ready", "backend_start_failed", "backend_connected", "backend_connect_failed",
    "acquisition_first_sample",
}
EXPORT_TIMINGS = {"export_completed", "export_failed", "export_cancelled"}
RESOURCE_EVENTS = {"client_resources", "backend_resources"}
MAX_DURATION_MS = 2**32 - 1
BROWSER_FIELDS = {
    "playback_window": {"elapsed_ms"},
    "playback_first_frame": {"elapsed_ms"},
    "playback_seek_frame": {"elapsed_ms"},
    "live_preview": {"window_ms", "frames", "max_frame_gap_ms", "buffer_wait_ms"},
    "export_admission": {"elapsed_ms", "retry_count", "outcome"},
    "export_save": {"elapsed_ms", "outcome", "export_diagnostic_id"},
}
EXPORT_REASONS = {
    "export_failed", "export_timeout", "insufficient_space", "integrity_failed",
    "annotation_capacity", "invalid_format", "unsupported_record_layout", "record_not_found",
}


def elapsed_ms(started: float) -> int:
    return max(0, round((monotonic() - started) * 1000))


def _copy_nonnegative_ints(target, source, names, maximum):
    for name in names:
        value = source.get(name)
        if type(value) is int and 0 <= value <= maximum:
            target[name] = value


def _browser_fields(fields):
    operation = fields.get("operation")
    required = BROWSER_FIELDS.get(operation) if isinstance(operation, str) else None
    if required is None:
        return {}
    safe = {"operation": operation}
    _copy_nonnegative_ints(
        safe, fields, required - {"outcome", "export_diagnostic_id"}, MAX_DURATION_MS,
    )
    if operation.startswith("export_"):
        outcome = fields.get("outcome")
        success = "accepted" if operation == "export_admission" else "saved"
        if outcome in (success, "cancelled", "failed"):
            safe["outcome"] = outcome
        if operation == "export_save":
            identity = fields.get("export_diagnostic_id")
            if isinstance(identity, str) and IDENTIFIER.fullmatch(identity):
                safe["export_diagnostic_id"] = identity
    return safe if required <= safe.keys() else {}


def is_sampled_box_probe(event):
    return (
        event["event_code"] in BOX_PROBE_EVENTS
        and event["details"].get("reason") in ("success", "not_paired")
        and "battery_reason" not in event["details"]
        and not event["details"].get("confirm_only")
    )


def is_routine(event):
    if event["event_code"] in BOX_PROBE_EVENTS:
        return is_sampled_box_probe(event)
    if (event["event_code"] == "browser_performance"
            and event["details"].get("operation") == "export_save"):
        return False
    return event["level"] == "info" and event["event_code"] not in FINAL_EVENTS


def box_read_timing(value):
    if not isinstance(value, dict):
        return None
    elapsed = value.get("elapsed_ms")
    if type(elapsed) is not int or not 0 <= elapsed < 2**32:
        return None
    safe = {"elapsed_ms": elapsed}
    retries = value.get("retry_count")
    if type(retries) is int and 0 <= retries <= 1:
        safe["retry_count"] = retries
    phases = value.get("timeout_phases")
    if isinstance(phases, list):
        safe["timeout_phases"] = [phase for phase in phases[:2] if phase in get_args(TimeoutPhase)]
    if value.get("shared_read") is True:
        safe["shared_read"] = True
    return safe


def capture_fault(stage: str, error: BaseException | None = None) -> dict:
    fault = {"stage": stage}
    if error is None:
        return fault
    fault["exception_type"] = type(error).__name__
    if isinstance(error, OSError):
        fault["errno"] = error.errno
    frames = deque(maxlen=4)
    trace = error.__traceback__
    while trace is not None:
        frame = trace.tb_frame
        module = frame.f_globals.get("__name__", "")
        if module.startswith("eeg_backend."):
            name = frame.f_code.co_filename.replace("\\", "/").rsplit("/", 1)[-1]
            suffix = "/__init__.py" if name == "__init__.py" else ".py"
            frames.append({
                "file": module.replace(".", "/") + suffix,
                "function": frame.f_code.co_name,
                "line": trace.tb_lineno,
            })
        trace = trace.tb_next
    fault["frames"] = list(frames)
    return _safe_capture_fault(fault)


def _safe_capture_fault(value):
    if (not isinstance(value, dict) or not isinstance(stage := value.get("stage"), str)
            or stage not in CAPTURE_STAGES):
        return {}
    result = {"stage": stage}
    exception_type = value.get("exception_type")
    if isinstance(exception_type, str) and PYTHON_NAME.fullmatch(exception_type):
        result["exception_type"] = exception_type
    error_number = value.get("errno")
    if type(error_number) is int and 0 <= error_number < 2**31:
        result["errno"] = error_number
    frames = value.get("frames")
    if isinstance(frames, list):
        safe_frames = []
        for frame in frames[-4:]:
            if not isinstance(frame, dict):
                continue
            file, function, line = (frame.get(key) for key in ("file", "function", "line"))
            if (
                isinstance(file, str) and len(file) <= 160 and SOURCE_FILE.fullmatch(file)
                and isinstance(function, str) and PYTHON_NAME.fullmatch(function)
                and type(line) is int and 0 < line < 2**31
            ):
                safe_frames.append({"file": file, "function": function, "line": line})
        if safe_frames:
            result["frames"] = safe_frames
    return result


def event_fields(fields, event_code=None):
    if event_code == "browser_performance":
        return _browser_fields(fields)
    safe = {}
    if event_code in LAUNCH_TIMINGS:
        _copy_nonnegative_ints(safe, fields, ("elapsed_ms",), MAX_DURATION_MS)
    if event_code in EXPORT_TIMINGS:
        _copy_nonnegative_ints(
            safe, fields, ("elapsed_ms", "worker_start_ms", "execution_ms"), MAX_DURATION_MS,
        )
        identity = fields.get("export_diagnostic_id")
        if isinstance(identity, str) and IDENTIFIER.fullmatch(identity):
            safe["export_diagnostic_id"] = identity
        reason = fields.get("reason")
        if event_code == "export_failed" and isinstance(reason, str) and reason in EXPORT_REASONS:
            safe["reason"] = reason
    if event_code in RESOURCE_EVENTS:
        roles = (
            ("main", "renderer", "other") if event_code == "client_resources"
            else ("backend",)
        )
        role = fields.get("process_role")
        if role in roles:
            safe["process_role"] = role
        _copy_nonnegative_ints(safe, fields, ("rss_bytes", "disk_free_bytes"), 2**53 - 1)
        _copy_nonnegative_ints(safe, fields, ("cpu_percent",), 1024 * 100)
    for key in ("exit_code", "count"):
        value = fields.get(key)
        if type(value) is int and -(2**31) <= value < 2**32:
            safe[key] = value
    for key, values in (("stage", STAGES), ("save_result", OUTCOMES)):
        value = fields.get(key)
        if isinstance(value, str) and value in values:
            safe[key] = value
    if event_code in {
        "acquisition_failed", "acquisition_read_timeout", "acquisition_buffer_overrun",
        "acquisition_worker_exited", "acquisition_save_failed",
    }:
        for key, values in (("reason", CAPTURE_REASONS), ("endpoint", CAPTURE_ENDPOINTS)):
            value = fields.get(key)
            if isinstance(value, str) and value in values:
                safe[key] = value
    if event_code in CAPTURE_FAULT_EVENTS and (fault := _safe_capture_fault(fields.get("fault"))):
        safe["fault"] = fault
    if event_code in CAPTURE_SUMMARY_EVENTS:
        _copy_nonnegative_ints(safe, fields, ("first_sample_ms", "save_ms"), MAX_DURATION_MS)
        _copy_nonnegative_ints(
            safe, fields, ("device_missing_samples", "preview_skipped_batches"), 2**53 - 1,
        )
        reason = fields.get("end_reason")
        if isinstance(reason, str) and reason in CAPTURE_END_REASONS:
            safe["end_reason"] = reason
        for key in ("received_samples", "saved_samples"):
            value = fields.get(key)
            if type(value) is int and 0 <= value < 2**53:
                safe[key] = value
        for key in ("recording_finalized", "index_committed"):
            value = fields.get(key)
            if type(value) is bool:
                safe[key] = value
    if event_code in BOX_EVENTS:
        for key, limit in (
            ("device_id", 2**63 - 1), ("elapsed_ms", 2**32 - 1), ("battery_pct", 100),
        ):
            value = fields.get(key)
            if type(value) is int and 0 <= value <= limit:
                safe[key] = value
        for key, values in (
            ("reason", BOX_REASONS), ("battery_reason", BOX_REASONS),
            ("mode", {"manual", "automatic"}), ("state", get_args(ConnectionState)),
        ):
            value = fields.get(key)
            if isinstance(value, str) and value in values:
                safe[key] = value
        ip_address = fields.get("ip_address")
        if isinstance(ip_address, str) and len(ip_address) <= 15:
            try:
                safe["ip_address"] = str(IPv4Address(ip_address))
            except ValueError:
                pass
    if event_code in BOX_TIMING_EVENTS:
        for key in ("identity", "battery", "diagnostic", "route", "overview", "tcp_status"):
            timing = box_read_timing(fields.get(key))
            if timing is not None:
                safe[key] = timing
    if event_code in {"acquisition_box_status", "acquisition_box_connection"}:
        probe_id = fields.get("probe_id")
        if isinstance(probe_id, str) and IDENTIFIER.fullmatch(probe_id):
            safe["probe_id"] = probe_id
    if event_code == "acquisition_box_status" and fields.get("confirm_only") is True:
        safe["confirm_only"] = True
    if event_code in ("acquisition_box_battery_diagnostic", "acquisition_box_diagnostic"):
        operation = fields.get("operation")
        if isinstance(operation, str) and operation in get_args(DiagnosticOperation):
            safe["operation"] = operation
    return safe


def log_files(log_dir: Path, source: str):
    if not stat.S_ISDIR(log_dir.lstat().st_mode):
        raise OSError("not a regular log directory")
    entries = []
    for path in log_dir.iterdir():
        match = LOG_FILE.fullmatch(path.name)
        if match and match[1] == source:
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode):
                entries.append((path, match[2], int(match[3]), info.st_size))
    return sorted(entries)


class DiagnosticWriter:
    def __init__(
        self,
        log_dir,
        run_id,
        version,
        *,
        segment_bytes=SEGMENT_BYTES,
        source_bytes=SOURCE_BYTES,
        clock=lambda: datetime.now().astimezone(),
        build=None,
    ):
        self.log_dir = Path(log_dir)
        self.run_id = run_id
        self.version = version
        self.clock = clock
        self.build = sanitize_build(build)
        self.segment_bytes = segment_bytes
        self.source_bytes = source_bytes
        self.pending = deque()
        self.condition = threading.Condition()
        self.box_probe_samples: dict[tuple[str, int | None, str | None], float] = {}
        self.closed = False
        self.dropped = 0
        self.day = ""
        self.target = None
        self.size = 0
        self.thread = threading.Thread(target=self._drain, daemon=True)
        self.thread.start()

    def record(self, event_code, **fields):
        definition = EVENTS.get(event_code)
        if definition is None or definition[0] != "backend":
            return
        occurred = self.clock()
        event = {
            "schema_version": 1,
            "occurred_at": occurred.isoformat(),
            "version": self.version,
            "level": definition[1],
            "source": "backend",
            "event_code": event_code,
            "run_id": self.run_id,
            "details": event_fields(fields, event_code),
        }
        identity = fields.get("acquisition_diagnostic_id")
        if isinstance(identity, str) and IDENTIFIER.fullmatch(identity):
            event["acquisition_diagnostic_id"] = identity
        if self.build is not None:
            event["build"] = self.build
        sampled_box_probe = is_sampled_box_probe(event)
        with self.condition:
            if self.closed:
                return
            if sampled_box_probe:
                details = event["details"]
                probe = (event_code, details.get("device_id"), details.get("operation"))
                now = monotonic()
                cutoff = now - BOX_PROBE_LOG_INTERVAL_SECONDS
                previous = self.box_probe_samples.get(probe)
                if previous is not None and previous > cutoff:
                    return
            if len(self.pending) >= 256:
                self.dropped += 1
                if is_routine(event):
                    return
                index = next((i for i, (_, item) in enumerate(self.pending) if is_routine(item)), 0)
                del self.pending[index]
            if sampled_box_probe:
                self.box_probe_samples = {
                    key: timestamp for key, timestamp in self.box_probe_samples.items()
                    if timestamp > cutoff
                }
                self.box_probe_samples[probe] = now
            self.pending.append((occurred, event))
            self.condition.notify()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify()
        self.thread.join(timeout=2)

    def _drain(self):
        try:
            self._prune(self.clock())
        except OSError:
            pass
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending)
                if not self.pending:
                    return
                occurred, event = self.pending.popleft()
                dropped, self.dropped = self.dropped, 0
            try:
                self._write(occurred, event)
                if dropped:
                    notice = {
                        **event,
                        "event_code": "backend_events_dropped",
                        "level": "warning",
                        "details": {"count": dropped},
                    }
                    notice.pop("acquisition_diagnostic_id", None)
                    self._write(occurred, notice)
            except OSError:
                self.target = None
                with self.condition:
                    self.dropped += dropped + 1

    def _prune(self, occurred, incoming=0):
        self.log_dir.mkdir(parents=True, exist_ok=True)
        cutoff = (occurred.date() - timedelta(days=13)).isoformat()
        files = log_files(self.log_dir, "backend")
        total = sum(size for _, _, _, size in files)
        for path, day, _, size in files:
            if day < cutoff or (path != self.target and total + incoming > self.source_bytes):
                path.unlink(missing_ok=True)
                total -= size
        return [entry for entry in files if entry[0].exists()]

    def _write(self, occurred, event):
        line = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        day = occurred.date().isoformat()
        if self.target is None or self.day != day or self.size + len(line) > self.segment_bytes:
            self.target = None
            files = self._prune(occurred, len(line))
            segment = max((seq for _, date, seq, _ in files if date == day), default=-1) + 1
            self.target = self.log_dir / f"backend-{day}-{segment:06}.jsonl"
            self.size = 0
            self.day = day
            with self.target.open("xb") as stream:
                stream.write(line)
        else:
            self._prune(occurred, len(line))
            with self.target.open("ab") as stream:
                stream.write(line)
        self.size += len(line)
