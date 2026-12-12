"""Generate short-lived report previews and PDFs from immutable EEG recordings."""

import logging
import math
import time
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Event, RLock, Timer
from typing import Literal
from uuid import UUID, uuid4

import numpy as np
from psutil import virtual_memory
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from eeg_backend.application import patients, settings
from eeg_backend.domain.acquisition import (
    INTERNAL_RECORD_SOURCES,
    DeviceDescriptor,
)
from eeg_backend.domain.exports import ExportCancelled, ExportError, ExportLimits, ExportSource
from eeg_backend.domain.patients import BEIJING, PatientError
from eeg_backend.domain.settings import MONTAGE_ELECTRODES, standard_electrode_name
from eeg_backend.exports.reader import fingerprint, inspect_record, iter_signal_blocks
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    IdentityConfiguration,
    IdentitySequence,
    LoginSession,
    User,
)

logger = logging.getLogger(__name__)
REPORT_SIGNAL_BATCH_BYTES = 64 * 1024**2
MAX_DOCUMENT_BYTES = 16 * 1024**2
RESULT_TTL_SECONDS = 15 * 60
ANALYSIS_STALL_TIMEOUT_SECONDS = 120
SOURCE_LABELS = {"ab32_test": "AB‑32 采集盒"}
# The AB‑32 and retired simulator record numbered channels in this format.
_NUMBERED_CHANNEL_ELECTRODES = {
    (str(index), f"EEG {index + 1}"): name for index, name in enumerate(MONTAGE_ELECTRODES)
}


class AnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    analysis_seconds: float = Field(ge=4, allow_inf_nan=False)
    channels: list[str] = Field(min_length=1, max_length=len(MONTAGE_ELECTRODES))
    window_seconds: Literal[4] = 4
    overlap_percent: Literal[50] = 50

    @field_validator("channels")
    @classmethod
    def standardize_channels(cls, values: list[str]) -> list[str]:
        return [standard_electrode_name(name) for name in values]


class ReportEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    institution: str = Field(max_length=128)
    comment: str = Field(max_length=300)
    doctor: str = Field(max_length=64)

    @field_validator("institution", "doctor", "comment")
    @classmethod
    def printable_text(cls, value, info):
        value = value.replace("\r\n", "\n").replace("\r", "\n")
        permitted = "\n\t" if info.field_name == "comment" else ""
        if any(not char.isprintable() and char not in permitted for char in value):
            raise ValueError("文字含有不支持的字符")
        value = value.strip()
        if info.field_name in {"comment", "doctor"} and not value:
            raise ValueError("请填写报告批注和报告医师签名")
        return value


@dataclass(frozen=True)
class Recording:
    source: ExportSource
    sample_rate: int
    sample_count: int
    channels: tuple[str, ...]

    @property
    def duration(self):
        return self.sample_count / self.sample_rate

    def options(self):
        return {
            "source_label": SOURCE_LABELS.get(self.source.source_type),
            "duration_seconds": self.duration,
            "start_seconds": 0,
            "duration_limit_seconds": self.duration,
            "analysis_seconds": self.duration,
            "channels": self.channels,
            "window_seconds": 4,
            "overlap_percent": 50,
            "qc_method": "autoreject",
            "flat_threshold_uv": 0.5,
            "filters": {
                "high_pass": "0.1 Hz",
                "low_pass": "关闭",
                "notch": "50 Hz",
            },
        }


def _recorded_channel_names(descriptor: DeviceDescriptor) -> tuple[str, ...]:
    names = tuple(
        standard_electrode_name(
            _NUMBERED_CHANNEL_ELECTRODES.get((channel.id, channel.name), channel.name.strip())
        )
        for channel in descriptor.channels
    )
    if any(not name or not name.isprintable() for name in names) or len(set(names)) != len(names):
        raise PatientError(409, "检查的通道名称无效或重复，无法生成报告")
    return names


def report_recording(db, config, patient_id, record_id):
    record = patients.get_record(db, patient_id, record_id)
    if record.source_type not in INTERNAL_RECORD_SOURCES:
        raise PatientError(409, "此检查暂不支持频谱分析，请选择已完成的内部采集记录")
    session = db.get(AcquisitionSession, record.acquisition_session_id)
    if session is None or session.state != "completed" or session.patient_id != patient_id:
        raise PatientError(409, "检查的原始采集尚未完成或无法读取")
    root = (config.data_dir.expanduser().resolve() / "records").resolve()
    key = Path(record.storage_key)
    if key.is_absolute() or ".." in key.parts or not record.storage_key:
        raise PatientError(409, "检查数据文件不可访问")
    original = root / key
    resolved = patients.record_path(record, config)
    if resolved is None or resolved != original:
        raise PatientError(409, "检查数据文件不存在或不可访问")
    if (
        not 160 < record.sample_rate <= 1000
        or not 1 <= record.channel_count <= len(MONTAGE_ELECTRODES)
        or session.sample_count < record.sample_rate // 2
    ):
        raise PatientError(409, "检查的采样参数或采集时长不支持频谱分析")
    try:
        descriptor = DeviceDescriptor.model_validate(session.descriptor)
    except ValidationError:
        raise PatientError(409, "检查的通道信息无法读取，无法生成报告") from None
    if (
        descriptor.source_type != record.source_type
        or descriptor.sample_rate_hz != record.sample_rate
        or len(descriptor.channels) != record.channel_count
    ):
        raise PatientError(409, "检查参数与采集记录不一致，无法生成报告")
    source = ExportSource(
        record_id=record.id, patient_id=patient_id, session_id=session.id, recording_dir=resolved,
        recording_patient_id=(session.snapshot or {}).get("_transfer_recording_patient_id"),
        source_type=record.source_type,
    )
    return record, Recording(
        source, record.sample_rate, session.sample_count,
        _recorded_channel_names(descriptor),
    )


def _report_metadata(db, record):
    patient = patients.patient_detail(db, record.patient_id)
    date = datetime.fromtimestamp(record.recorded_at, BEIJING).date()
    birth = patient.birth_date
    age = date.year - birth.year - ((date.month, date.day) < (birth.month, birth.day))
    sex = {"male": "男", "female": "女", "unknown": "未记录"}[patient.sex]
    return {
        "institution": settings.get_institution(db).institution_name,
        "patient_name": patient.name,
        "examination_number": record.eeg_number,
        "recorded_at": record.recorded_at,
        "sex_age": f"{sex} / {f'{age} 岁' if age >= 0 else '未记录'}",
        "source_label": SOURCE_LABELS.get(record.source_type),
    }


def allocate_report_number(db, generated_at):
    """Caller owns a write transaction. A separate kind keeps numbering independent."""
    configuration = db.get(IdentityConfiguration, 1)
    if configuration is None:
        raise PatientError(503, "报告编号暂不可用，请联系管理员")
    day = datetime.fromtimestamp(generated_at, BEIJING).strftime("%Y%m%d")
    key = (configuration.node_uid, day, "R")
    sequence = db.get(IdentitySequence, key)
    if sequence is None:
        sequence = IdentitySequence(node_uid=key[0], day=day, kind="R", next_value=1)
        db.add(sequence)
    else:
        sequence.next_value += 1
    return f"EEG-QAR-{day}-{sequence.next_value:05d}"


def _selection(recording, values):
    if values.start_seconds >= recording.duration:
        raise PatientError(422, "分析起点必须早于采集结束")
    sample_span = values.analysis_seconds * recording.sample_rate
    if not math.isfinite(sample_span):
        raise PatientError(422, "分析范围超出采集时长")
    start = round(values.start_seconds * recording.sample_rate)
    count = round(sample_span)
    nfft = math.floor(values.window_seconds * recording.sample_rate + 0.5)
    hop = 2 * recording.sample_rate
    first_window = ((start + hop - 1) // hop) * hop
    if start + count > recording.sample_count or first_window + nfft > start + count:
        raise PatientError(422, "分析范围超出采集时长或不足一个完整窗口")
    channels = tuple(values.channels)
    if len(set(channels)) != len(channels) or not set(channels).issubset(recording.channels):
        raise PatientError(422, "分析通道必须来自该条检查记录且不能重复")
    return start, count, tuple(recording.channels.index(name) for name in channels)


@dataclass
class ReportJob:
    session: str
    user_id: int
    recording: Recording
    values: AnalysisInput
    state: str = "pending"
    progress: int = 0
    message: str = ""
    cancel: Event = field(default_factory=Event)
    expiry: Timer | None = None
    preview: dict | None = None
    charts: dict[str, bytes] | None = None
    fingerprints: dict | None = None
    artifact: tuple[UUID, ReportEdits, bytes] | None = None

    def view(self):
        return {
            "id": str(self.values.request_id),
            "state": self.state,
            "progress": self.progress,
            **({"message": self.message} if self.message else {}),
            **({"report": self.preview} if self.preview else {}),
        }


class SpectralReports:
    def __init__(self, engine, config, *, exit_pending=lambda: False):
        self.engine = engine
        self.config = config
        self.exit_pending = exit_pending
        self._lock = RLock()
        self._rendering_pdf = False
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eeg-spectrum")
        self._active: UUID | None = None
        self._jobs: dict[UUID, ReportJob] = {}

    def start(self, db, session, uid, patient_id, record_id, values):
        with self._lock:
            if self.exit_pending():
                raise PatientError(409, "工作站正在退出，请稍候。")
            job = self._jobs.get(values.request_id)
            if job is not None:
                self._check_owner(job, session)
                if (
                    job.values != values or job.recording.source.record_id != record_id
                    or job.recording.source.patient_id != patient_id
                ):
                    raise PatientError(409, "此报告请求已用于其他分析参数，请重新生成")
                self._check_record(db, job)
                return job.view()
            if self._active is not None or len(self._jobs) >= 4:
                raise PatientError(429, "频谱报告任务繁忙，请稍后重试")
            record, recording = report_recording(db, self.config, patient_id, record_id)
            selection = _selection(recording, values)
            metadata = _report_metadata(db, record)
            job = ReportJob(session, uid, recording, values)
            self._jobs[values.request_id] = job
            self._active = values.request_id
            self._worker.submit(self._analyze, job, metadata, selection)
            return job.view()

    @staticmethod
    def _check_owner(job, session):
        if job is None or job.session != session:
            raise PatientError(404, "报告不存在或已过期，请重新生成")

    @staticmethod
    def _check_record(db, job):
        source = job.recording.source
        patients.get_record(db, source.patient_id, source.record_id)

    def _verified_session(self, db, job):
        valid = db.scalar(
            select(LoginSession.token_hash)
            .join(User, LoginSession.user_id == User.id)
            .where(
                LoginSession.token_hash == job.session, LoginSession.user_id == job.user_id,
                LoginSession.expires_at > int(time.time()), User.is_active.is_(True),
            )
        )
        if not valid:
            raise PatientError(401, "登录已过期，请重新登录后生成报告")

    def _analyze(self, job, metadata, selection):
        deadline = time.monotonic() + ANALYSIS_STALL_TIMEOUT_SECONDS
        source = job.recording.source
        values = job.values

        def cancelled():
            return job.cancel.is_set() or time.monotonic() >= deadline

        def mark_active():
            nonlocal deadline
            if cancelled():
                raise ExportCancelled()
            deadline = time.monotonic() + ANALYSIS_STALL_TIMEOUT_SECONDS

        def advance(percent):
            mark_active()
            with self._lock:
                if not job.cancel.is_set():
                    job.progress = max(job.progress, percent)

        def scan_progress(stage, fraction):
            start, span = {"validating": (0, 20), "scanning": (20, 25)}[stage]
            advance(start + round(fraction * span))

        try:
            from eeg_backend.reports.analysis import analyze_batches
            from eeg_backend.reports.rendering import draw_charts

            scan = inspect_record(source, ExportLimits(), scan_progress, cancelled)
            recording = job.recording
            if (
                scan.sample_count != recording.sample_count
                or scan.descriptor.sample_rate_hz != recording.sample_rate
                or _recorded_channel_names(scan.descriptor) != recording.channels
            ):
                raise PatientError(409, "检查参数与原始记录不一致，无法生成报告")
            first, count, indices = selection
            # Calibrate on the whole session and filter full continuous spans,
            # even when the requested PSD output covers only a subrange.
            read_start, read_stop = 0, recording.sample_count
            read_count = recording.sample_count
            channel_bytes = read_count * np.dtype(np.float64).itemsize
            # Reserve calibration storage as well as full-channel filter copies.
            available_batch_bytes = virtual_memory().available // 4
            calibration_bytes = (
                min(256, read_count // recording.sample_rate)
                * len(indices) * recording.sample_rate * 8
            )
            if channel_bytes + calibration_bytes > available_batch_bytes:
                raise PatientError(409, "工作站可用内存不足，无法完成全程频谱分析")
            batch_bytes = min(REPORT_SIGNAL_BATCH_BYTES, available_batch_bytes - calibration_bytes)
            group_size = max(1, batch_bytes // channel_bytes)

            def verify_input():
                if fingerprint(source.recording_dir) != scan.fingerprints:
                    raise PatientError(409, "分析期间原始记录发生变化，请重新生成报告")

            def read_channels(begin, end):
                verify_input()
                selected = indices[begin:end]
                samples = np.empty((len(selected), read_count), dtype=np.float64)
                position = 0
                for block in iter_signal_blocks(scan, start=read_start, stop=read_stop):
                    mark_active()
                    next_position = position + len(block)
                    samples[:, position:next_position] = block[:, selected].T
                    position = next_position
                verify_input()
                return samples

            options = values.model_dump(exclude={"request_id", "channels"})
            options["start_sample"] = first
            options["boundaries"] = sorted({
                *(pause.sample_index for pause in scan.pauses),
                *(gap["sample_index"] for gap in scan.gaps),
            })
            try:
                result = analyze_batches(
                    read_channels, recording.sample_rate, values.channels, options, cancelled,
                    sample_count=read_count, channels_per_batch=group_size,
                    analysis_slice=slice(first, first + count),
                    progress=lambda fraction: advance(45 + round(fraction * 30)),
                )
            except ValueError as error:
                if cancelled():
                    raise ExportCancelled() from None
                raise PatientError(409, str(error)) from None
            if cancelled():
                raise ExportCancelled()
            advance(75)
            charts = draw_charts(result)
            if cancelled():
                raise ExportCancelled()
            verify_input()
            if sum(map(len, charts.values())) > MAX_DOCUMENT_BYTES:
                raise PatientError(409, "报告图像过大，请缩小分析范围后重试")
            advance(95)
            with Session(self.engine) as db:
                db.execute(text("BEGIN IMMEDIATE"))
                self._verified_session(db, job)
                self._check_record(db, job)
                generated_at = int(time.time())
                number = allocate_report_number(db, generated_at)
                db.commit()
            preview = {
                **metadata, "number": number, "generated_at": generated_at,
                **{key: result[key] for key in ("parameters", "summary", "regions")},
                "charts": {
                    key: "data:image/png;base64," + b64encode(value).decode("ascii")
                    for key, value in charts.items()
                },
            }
            with self._lock:
                if not job.cancel.is_set():
                    job.state, job.progress, job.preview = "ready", 100, preview
                    job.charts, job.fingerprints = charts, scan.fingerprints
        except (PatientError, ExportError) as error:
            job.message = error.detail if isinstance(error, PatientError) else error.message
        except ExportCancelled:
            job.message = "频谱分析超时，请重新生成报告"
        except Exception as error:
            logger.error("Spectral report failed: %s", type(error).__name__)
            job.message = "无法生成频谱报告，请检查原始记录后重试"
        finally:
            with self._lock:
                self._active = None
                if not job.cancel.is_set():
                    if job.state == "pending":
                        job.state = "failed"
                    job.expiry = Timer(
                        RESULT_TTL_SECONDS, self.remove, (values.request_id, job.session),
                    )
                    job.expiry.daemon = True
                    job.expiry.start()

    def _get(self, db, report_id, session):
        job = self._jobs.get(report_id)
        self._check_owner(job, session)
        self._check_record(db, job)
        return job

    def view(self, db, report_id, session):
        with self._lock:
            return self._get(db, report_id, session).view()

    def remove(self, report_id, session):
        with self._lock:
            job = self._jobs.get(report_id)
            if job is not None and job.session == session:
                self._jobs.pop(report_id)
                job.cancel.set()
                if job.expiry is not None:
                    job.expiry.cancel()

    @staticmethod
    def _verify_input(job):
        try:
            if fingerprint(job.recording.source.recording_dir) == job.fingerprints:
                return
        except (OSError, ExportError):
            pass
        raise PatientError(409, "原始记录发生变化，请重新生成报告")

    def prepare_pdf(self, db, report_id, session, edits):
        from eeg_backend.reports.rendering import render_pdf

        with self._lock:
            if self.exit_pending():
                raise PatientError(409, "工作站正在退出，请稍候。")
            job = self._get(db, report_id, session)
            if job.state != "ready":
                raise PatientError(409, "报告尚未生成")
            self._verify_input(job)
            if job.artifact and job.artifact[1] == edits:
                return job.artifact[0], job.preview["number"]
            if self._rendering_pdf:
                raise PatientError(429, "报告导出繁忙，请稍后重试")
            self._rendering_pdf = True
        try:
            # End the read transaction while rendering, then recheck access.
            db.rollback()
            try:
                content = render_pdf(job.preview, edits.model_dump(), job.charts)
            except Exception as error:
                logger.error("Report PDF render failed: %s", type(error).__name__)
                raise PatientError(409, "PDF 生成失败，请检查批注和医师姓名后重试") from None
            if len(content) > MAX_DOCUMENT_BYTES or not content.startswith(b"%PDF-"):
                raise PatientError(409, "生成的 PDF 无法导出")
            with self._lock:
                job = self._get(db, report_id, session)
                self._verified_session(db, job)
                self._verify_input(job)
                artifact_id = uuid4()
                job.artifact = (artifact_id, edits, content)
                return artifact_id, job.preview["number"]
        finally:
            with self._lock:
                self._rendering_pdf = False

    def download(self, db, report_id, artifact_id, session):
        with self._lock:
            job = self._get(db, report_id, session)
            if not job.artifact or job.artifact[0] != artifact_id:
                raise PatientError(404, "PDF 不存在或已更新，请重新导出")
            self._verify_input(job)
            return job.artifact[2], job.preview["number"], job.recording.source.record_id

    def busy(self) -> bool:
        with self._lock:
            return self._active is not None or self._rendering_pdf

    def close(self):
        with self._lock:
            for report_id, job in list(self._jobs.items()):
                self.remove(report_id, job.session)
        self._worker.shutdown(wait=True, cancel_futures=True)
