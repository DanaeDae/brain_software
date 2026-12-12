"""One converter, bounded ephemeral results, and authorization on every download."""

import hashlib
import multiprocessing as mp
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from eeg_backend.application.audit import audit_event
from eeg_backend.domain.acquisition import INTERNAL_RECORD_SOURCES
from eeg_backend.domain.exports import (
    RUNNING_EXPORT_STATES,
    ExportError,
    ExportFailure,
    ExportFile,
    ExportJobView,
    ExportLimits,
    ExportSource,
)
from eeg_backend.exports.reader import fingerprint
from eeg_backend.exports.worker import ExportWorkerConfig, export_worker_main
from eeg_backend.infrastructure.persistence.models import AcquisitionSession, Examination, Patient
from eeg_backend.platform.windows.processes import start_without_console


@dataclass
class _Job:
    view: ExportJobView
    owner: int
    key: str
    source: ExportSource
    directory: Path
    reserved: float
    finished: float | None = None
    worker_started: float | None = None
    process: object = None
    commands: object = None
    events: object = None
    thread: object = None
    done: bool = False
    leases: int = 0
    file: ExportFile | None = None
    stopped_at: float | None = None
    namespace: str = "desktop"
    retired: bool = False
    sources: tuple[ExportSource, ...] = ()


@dataclass
class DownloadLease:
    path: Path
    filename: str
    _release: object = field(repr=False)
    _released: bool = field(default=False, repr=False)

    def release(self):
        self._release(self)


class ExportManager:
    def __init__(
        self, engine, settings, *, limits=None, clock=time.monotonic,
        diagnostics=None, audit=None, on_disk_error=None, exit_pending=lambda: False,
    ):
        self.diagnostics = diagnostics
        self.audit = audit
        self.on_disk_error = on_disk_error
        self.exit_pending = exit_pending
        self.engine, self.settings = engine, settings
        self.limits, self.clock = limits or ExportLimits(), clock
        self.root = settings.data_dir.expanduser().resolve() / "exports"
        if self.root.is_symlink():
            raise RuntimeError("exports must be a real local directory")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.jobs = {}
        self.active = None
        self.closed = False
        # Only UUID directories owned by this subsystem are eligible for cleanup.
        for path in self.root.iterdir():
            try:
                UUID(path.name)
            except ValueError:
                continue
            self._remove(path)
        self._stop = threading.Event()
        self._sweeper = threading.Thread(target=self._sweep, daemon=True)
        self._sweeper.start()

    def _sweep(self):
        while not self._stop.wait(0.5):
            try:
                self.cleanup()
            except OSError:
                # A transient filesystem failure is retried; authorization never depends on this.
                continue

    def _remove(self, directory):
        if directory.is_symlink() or directory.parent != self.root:
            return
        if directory.exists() and directory.resolve().is_relative_to(self.root.resolve()):
            shutil.rmtree(directory)

    def _source(self, owner, patient_id, record_id):
        with Session(self.engine) as db:
            record = db.get(Examination, record_id)
            patient = db.get(Patient, patient_id)
            if (
                record is None
                or record.patient_id != patient_id
                or record.deleted_at is not None
                or patient is None
                or patient.deleted_at is not None
            ):
                raise ExportError("record_not_found", "检查记录不存在或已删除", 404)
            session = (
                db.get(AcquisitionSession, record.acquisition_session_id)
                if record.acquisition_session_id
                else None
            )
            if (
                session is None
                or record.source_type not in INTERNAL_RECORD_SOURCES
                or session.state != "completed"
            ):
                raise ExportError("unsupported_source", "此记录仅支持原文件下载")
            root = self.settings.data_dir.expanduser().resolve() / "records"
            path = root / record.storage_key
            if (
                Path(record.storage_key).is_absolute()
                or path.is_symlink()
                or not path.resolve().is_relative_to(root.resolve())
            ):
                raise ExportError("integrity_failed", "原始记录路径无效")
            fingerprint(path)
            return ExportSource(
                record_id=record_id,
                eeg_number=record.eeg_number,
                patient_id=patient_id,
                recording_patient_id=(session.snapshot or {}).get("_transfer_recording_patient_id"),
                session_id=session.id,
                recording_dir=path,
                patient={
                    "name": patient.name,
                    "birth_date": patient.birth_date.isoformat(),
                    "sex": patient.sex,
                },
                device=record.device_snapshot or {},
                source_type=record.source_type,
            )

    def _used(self):
        total = 0
        for job in self.jobs.values():
            for path in job.directory.glob("*"):
                try:
                    if path.is_file() and not path.is_symlink():
                        total += path.stat().st_size
                except FileNotFoundError:
                    # The worker atomically renames .partial to its final name.
                    # Its own size limit and the publication check still enforce quota.
                    continue
        return total

    def _view(self, job):
        return job.view.model_copy(deep=True)

    def create(self, owner_id, patient_id, record_id, values, *, namespace="desktop"):
        return self._create(owner_id, [(patient_id, record_id)], values, namespace=namespace)

    def create_batch(self, owner_id, values):
        return self._create(
            owner_id, [(record.patient_id, record.record_id) for record in values.records], values
        )

    def _validate_sources(self, job):
        for source in job.sources or (job.source,):
            self._source(job.owner, source.patient_id, source.record_id)

    def _create(self, owner_id, references, values, *, namespace="desktop"):
        with self.lock:
            if self.exit_pending():
                raise ExportError("desktop_shutting_down", "工作站正在退出，请稍候。")
            self.cleanup()
            sources = tuple(self._source(owner_id, pid, rid) for pid, rid in references)
            source = sources[0]
            key = str(values.request_key)
            for job in self.jobs.values():
                if job.retired:
                    continue
                # External keys belong to an application generation across all clinical owners.
                # Desktop keys retain their existing per-user scope.
                same_scope = job.owner == owner_id or namespace.startswith("integration:")
                if same_scope and job.key == key and job.namespace == namespace:
                    previous = [(item.patient_id, item.record_id)
                                for item in job.sources or (job.source,)]
                    if previous != references or job.view.format != values.format:
                        raise ExportError("request_key_conflict", "请求键已用于其他记录或格式")
                    return self._view(job)
            if self.closed or self.active is not None:
                raise ExportError("export_busy", "已有文件正在导出，请稍后重试")
            if len(self.jobs) >= self.limits.max_jobs:
                raise ExportError("export_busy", "临时导出数量已达上限，请稍后重试")
            available = self.limits.max_bytes - self._used()
            # Admission estimate is conservative for ordinary files; live growth is also checked.
            estimates = [max(4096, (item.recording_dir / "samples.bin").stat().st_size)
                         for item in sources]
            # A batch holds the archive and one standard member during its streaming copy.
            estimated = (sum(estimates) + max(estimates) + 4096 * len(sources)
                         if len(sources) > 1 else estimates[0])
            if (
                available < estimated
                or shutil.disk_usage(self.root).free < estimated + self.limits.reserve_bytes
            ):
                raise ExportError("insufficient_space", "导出临时空间不足")
            identity = str(uuid4())
            directory = self.root / identity
            directory.mkdir()
            job = _Job(
                ExportJobView(
                    job_id=identity,
                    record_id=source.record_id,
                    record_count=len(sources),
                    current_record_id=source.record_id,
                    format=values.format,
                    estimated_bytes=estimated,
                ),
                owner_id,
                key,
                source,
                directory,
                self.clock(),
            )
            job.namespace = namespace
            job.sources = sources
            self.jobs[identity] = job
            self.active = identity
            context = mp.get_context("spawn")
            child_commands, job.commands = context.Pipe(duplex=False)
            job.events, child_events = context.Pipe(duplex=False)
            config = ExportWorkerConfig(
                job_id=identity,
                source=source,
                sources=list(sources) if len(sources) > 1 else [],
                format=values.format,
                destination=directory / ("result.zip" if len(sources) > 1
                                         else f"result.{values.format}"),
                limits=self.limits.model_copy(update={"max_bytes": available}),
            )
            job.process = context.Process(
                target=export_worker_main, args=(config, child_commands, child_events), daemon=True
            )
            try:
                # The Windows desktop shutdown listener is blocked on the parent's stdin pipe.
                start_without_console(job.process)
            except Exception:
                job.commands.close()
                job.events.close()
                self.active = None
                job.done = True
                self._terminal(job, "failed", "export_failed", "无法启动导出进程")
                self._remove(directory)
            finally:
                child_commands.close()
                child_events.close()
            if not job.done:
                job.thread = threading.Thread(target=self._supervise, args=(job,), daemon=True)
                job.thread.start()
            return self._view(job)

    def _terminal(self, job, state, code=None, message=None):
        if job.view.state not in RUNNING_EXPORT_STATES:
            return
        job.view.state, job.view.stage = state, None
        audit_event(self.audit, "export.generate", "record", job.source.record_id,
                    result={"ready": "success", "cancelled": "interrupted"}.get(state, "failed"),
                    operation_id=job.view.job_id, event_id=f"export:{job.view.job_id}")
        job.finished = self.clock()
        if self.diagnostics is not None:
            event = {
                "ready": "export_completed",
                "failed": "export_failed",
                "cancelled": "export_cancelled",
            }
            identity = hashlib.sha256(f"eeg-export-diagnostics:v1:{job.view.job_id}".encode())
            timings = {"elapsed_ms": round((job.finished - job.reserved) * 1000)}
            if job.worker_started is not None:
                timings["worker_start_ms"] = round((job.worker_started - job.reserved) * 1000)
                timings["execution_ms"] = round((job.finished - job.worker_started) * 1000)
            self.diagnostics.record(
                event[state], export_diagnostic_id=identity.hexdigest()[:32],
                reason=code, **timings,
            )
        if code == "insufficient_space" and self.on_disk_error is not None:
            self.on_disk_error()
        if code:
            job.view.error = ExportFailure(code=code, message=message)
        if state == "ready":
            job.view.progress = 1
            job.view.completed_count = job.view.record_count
            job.view.current_record_id = None
        else:
            job.stopped_at = time.monotonic()
            try:
                job.commands.send("cancel")
            except (OSError, BrokenPipeError):
                pass

    def _owned(self, owner, job_id, namespace="desktop"):
        job = self.jobs.get(job_id)
        if job is None or job.retired or (
            job.finished is not None and self.clock() - job.finished >= self.limits.ttl_seconds
        ):
            raise ExportError("export_not_found", "导出任务已失效，请重新导出", 404)
        if owner != job.owner or job.namespace != namespace:
            raise ExportError("export_forbidden", "无权访问此导出任务", 403)
        return job

    def get(self, owner_id, job_id, *, namespace="desktop"):
        with self.lock:
            job = self._owned(owner_id, job_id, namespace)
            self.cleanup()
            if job.view.state == "ready" or job.view.record_count > 1:
                self._validate_sources(job)
            return self._view(job)

    def cancel(self, owner_id, job_id, *, namespace="desktop"):
        with self.lock:
            job = self._owned(owner_id, job_id, namespace)
            self._terminal(job, "cancelled")
            if namespace == "desktop":
                job.retired = True
                job.view = job.view.model_copy(update={
                    "state": "cancelled", "stage": None, "progress": 0,
                    "filename": None, "size_bytes": None, "sha256": None, "error": None,
                })
                try:
                    self.cleanup()
                except OSError:
                    # Retirement is immediate; the sweeper retries filesystem cleanup.
                    pass
            return self._view(job)

    def discard(self, owner_id, job_id, *, namespace):
        """Retire a private one-shot result; active leases/worker exit still gate deletion."""
        with self.lock:
            job = self._owned(owner_id, job_id, namespace)
            self._terminal(job, "cancelled")
            job.finished = self.clock() - self.limits.ttl_seconds
            self.cleanup()

    def acquire_download(self, owner_id, job_id, *, namespace="desktop"):
        with self.lock:
            job = self._owned(owner_id, job_id, namespace)
            self.cleanup()
            self._validate_sources(job)
            if job.view.state != "ready" or job.file is None or not job.file.path.is_file():
                raise ExportError("export_not_ready", "导出文件尚未就绪")
            job.leases += 1

            def release(lease):
                with self.lock:
                    if not lease._released:
                        lease._released = True
                        job.leases -= 1
                        if job.namespace == "desktop":
                            job.retired = True
                        try:
                            self.cleanup()
                        except OSError:
                            # A completed response must not fail on deferred cleanup.
                            pass

            return DownloadLease(job.file.path, job.file.filename, release)

    def cleanup(self):
        with self.lock:
            now = self.clock()
            for identity, job in list(self.jobs.items()):
                if job.view.state in RUNNING_EXPORT_STATES:
                    if now - job.reserved >= self.limits.timeout_seconds:
                        self._terminal(job, "failed", "export_timeout", "导出超时，请重试")
                    elif (
                        self._used() > self.limits.max_bytes
                        or shutil.disk_usage(self.root).free < self.limits.reserve_bytes
                    ):
                        self._terminal(job, "failed", "insufficient_space", "导出临时空间不足")
                elif job.done and not job.leases and (
                    job.retired or now - job.finished >= self.limits.ttl_seconds
                ):
                    self._remove(job.directory)
                    del self.jobs[identity]

    def _message(self, job, message):
        if job.view.state not in RUNNING_EXPORT_STATES:
            return
        kind = message["type"]
        if kind == "progress":
            if job.worker_started is None:
                job.worker_started = self.clock()
            job.view.stage = job.view.state = message["stage"]
            job.view.progress = max(job.view.progress, message["progress"])
            job.view.completed_count = message.get("completed_count", job.view.completed_count)
            job.view.current_record_id = message.get(
                "current_record_id", job.view.current_record_id
            )
        elif kind == "ready":
            result = ExportFile.model_validate(message["file"])
            expected = job.directory / ("result.zip" if job.view.record_count > 1
                                        else f"result.{job.view.format}")
            if result.path != expected or expected.is_symlink() or not expected.is_file():
                raise ExportError("export_failed", "导出结果路径无效")
            self._validate_sources(job)
            if self._used() > self.limits.max_bytes:
                raise ExportError("insufficient_space", "导出临时空间不足")
            job.file = result
            job.view.sha256 = result.sha256
            job.view.filename, job.view.size_bytes = result.filename, result.size_bytes
            self._terminal(job, "ready")
        elif kind == "failed":
            self._terminal(job, "failed", message["code"], message["message"])
        elif kind == "cancelled":
            self._terminal(job, "cancelled")

    def _supervise(self, job):
        try:
            eof = False
            while True:
                if not eof and job.events.poll(0.05):
                    try:
                        message = job.events.recv()
                    except EOFError:
                        eof = True
                    else:
                        with self.lock:
                            self._message(job, message)
                self.cleanup()
                if job.stopped_at is not None and time.monotonic() - job.stopped_at > 2:
                    if job.process.is_alive():
                        job.process.kill()
                if not job.process.is_alive():
                    # Drain a ready message already buffered before observing process exit.
                    while not eof and job.events.poll():
                        try:
                            with self.lock:
                                self._message(job, job.events.recv())
                        except EOFError:
                            eof = True
                    break
                if eof:
                    time.sleep(0.05)
        except Exception as error:
            with self.lock:
                failure = (
                    error
                    if isinstance(error, ExportError)
                    else ExportError("export_failed", "导出进程异常退出")
                )
                self._terminal(job, "failed", failure.code, failure.message)
        finally:
            if job.process.is_alive():
                job.process.kill()
            job.process.join(5)
            job.commands.close()
            job.events.close()
            with self.lock:
                self._terminal(job, "failed", "export_failed", "导出进程异常退出")
                job.done = True
                self.active = None
                try:
                    if job.view.state != "ready" and not job.leases:
                        self._remove(job.directory)
                    self.cleanup()
                except OSError:
                    pass

    def busy(self) -> bool:
        with self.lock:
            return self.active is not None or any(job.leases for job in self.jobs.values())

    def shutdown(self):
        self._stop.set()
        with self.lock:
            self.closed = True
            jobs = list(self.jobs.values())
            for job in jobs:
                self._terminal(job, "cancelled")
        for job in jobs:
            if job.thread:
                job.thread.join(8)
        self._sweeper.join(2)
