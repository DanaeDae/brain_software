"""Import-safe spawn entry; command EOF is also cancellation."""

import hashlib
import time
from pathlib import Path

from pydantic import BaseModel, Field

from eeg_backend.domain.exports import (
    ExportCancelled,
    ExportError,
    ExportFormat,
    ExportLimits,
    ExportSource,
)


class ExportWorkerConfig(BaseModel):
    job_id: str
    source: ExportSource
    sources: list[ExportSource] = Field(default_factory=list)
    format: ExportFormat
    destination: Path
    limits: ExportLimits


def export_worker_main(config, commands, events):
    from eeg_backend.exports.writer import convert_record

    stopped = False
    last_sent = -1.0
    published = False

    def cancelled():
        nonlocal stopped
        try:
            while commands.poll():
                if commands.recv() == "cancel":
                    stopped = True
        except (EOFError, OSError):
            stopped = True
        return stopped

    def report(stage, value, *, index=0, current=None, force=False):
        nonlocal last_sent
        if cancelled():
            raise ExportCancelled()
        now = time.monotonic()
        if not force and now - last_sent < 0.1:
            return
        base, weight = {
            "validating": (0, 0.2),
            "scanning": (0.2, 0.2),
            "writing": (0.4, 0.45),
            "verifying": (0.85, 0.15),
            "packing": (0, 1),
        }[stage]
        value = min(1, max(0, value))
        progress = base + weight * value
        completed = 0
        if config.sources:
            progress = (
                index + (0.9 * progress if stage != "packing" else 0.9 + 0.1 * value)
            ) / len(config.sources)
            completed = index + int(stage == "packing" and value == 1)
        events.send(
            {
                "type": "progress",
                "stage": stage,
                "progress": progress,
                "completed_count": completed,
                "current_record_id": current or config.source.record_id,
            }
        )
        last_sent = now

    try:
        if config.sources:
            from eeg_backend.exports.batch import convert_batch

            result = convert_batch(
                config, convert_record=convert_record, report=report, cancelled=cancelled
            )
        else:
            result = convert_record(
                config.source,
                config.format,
                config.destination,
                limits=config.limits,
                report=report,
                cancelled=cancelled,
            )
        if cancelled():
            raise ExportCancelled()
        checksum = hashlib.sha256()
        with result.path.open("rb") as source:
            while block := source.read(256 * 1024):
                if cancelled():
                    raise ExportCancelled()
                checksum.update(block)
        result.sha256 = checksum.hexdigest()
        events.send({"type": "ready", "file": result.model_dump(mode="json")})
        published = True
    except ExportCancelled:
        try:
            events.send({"type": "cancelled"})
        except (BrokenPipeError, OSError):
            pass
    except Exception as error:
        failure = (
            error
            if isinstance(error, ExportError)
            else ExportError("export_failed", "标准文件导出失败")
        )
        try:
            events.send({"type": "failed", "code": failure.code, "message": failure.message})
        except (BrokenPipeError, OSError):
            pass
    finally:
        # Only a file this invocation created may be removed.
        if not published and "result" in locals():
            config.destination.unlink(missing_ok=True)
        commands.close()
        events.close()
