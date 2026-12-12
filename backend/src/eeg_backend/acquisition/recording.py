"""Crash-recoverable internal records. These files are not EDF/BDF."""

import hashlib
import json
import os
import re
import stat
import struct
import time
import zipfile
from contextlib import ExitStack, suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel

from eeg_backend.domain.acquisition import DeviceDescriptor, RecordingPause, SampleBatch, SourceType

RECORD_FILES = ("manifest.json", "samples.bin", "timestamps.bin", "events.jsonl", "blocks.jsonl")
_RECOVERY_CHECK = ".recovery-check"
_EMPTY_HASH = hashlib.sha256(b"").hexdigest()


def export_recording(
    path: Path, destination: Path, *, session_id: str, source_type: SourceType
) -> Path:
    summary = recover_recording(path).summary
    if summary is None or summary.session_id != session_id or summary.source_type != source_type:
        raise ValueError("记录未通过完整性校验")
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in RECORD_FILES:
            source = path / name
            if source.is_symlink() or not source.resolve().is_relative_to(path.resolve()):
                raise ValueError("记录路径不可访问")
            archive.write(source, name)
    return destination


class RecordingSummary(BaseModel):
    session_id: str
    path: Path
    sample_count: int
    duration_seconds: float
    size_bytes: int
    source_type: SourceType


class RecoveryResult(BaseModel):
    session_id: str
    state: str
    valid_sample_count: int
    summary: RecordingSummary | None = None
    error_code: str | None = None


def _atomic_json(path: Path, value: dict):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, allow_nan=False)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def failed_partial_fingerprint(path: Path) -> bytes | None:
    """This key can skip repeat diagnostics for a failed partial, never validate a record."""
    try:
        directory = path.lstat()
        if (
            not stat.S_ISDIR(directory.st_mode)
            or getattr(directory, "st_file_attributes", 0) & 0x400
        ):
            return None
        metadata = [(directory.st_dev, directory.st_ino)]
        for name in RECORD_FILES:
            info = (path / name).lstat()
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return None
            metadata.append(
                (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            )
        return hashlib.sha256(f"v1:{metadata!r}".encode()).hexdigest().encode()
    except OSError:
        return None


def was_recovered(path: Path, fingerprint: bytes) -> bool:
    marker = path / _RECOVERY_CHECK
    try:
        info = marker.lstat()
        if (
            not stat.S_ISREG(info.st_mode) or info.st_size != len(fingerprint)
            or getattr(info, "st_file_attributes", 0) & 0x400
        ):
            return False
        flags = (
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(os.open(marker, flags), "rb") as stream:
            return os.path.samestat(info, os.fstat(stream.fileno())) and (
                stream.read(len(fingerprint) + 1) == fingerprint
            )
    except OSError:
        return False


def remember_recovery(path: Path, fingerprint: bytes) -> None:
    temporary = None
    try:
        if failed_partial_fingerprint(path) != fingerprint:
            return
        with NamedTemporaryFile(dir=path, prefix=".recovery-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(fingerprint)
        temporary.replace(path / _RECOVERY_CHECK)
    except OSError:
        pass  # An unavailable marker falls back to a full check on the next start.
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


class RecordingWriter:
    def __init__(
        self,
        root: Path,
        session_id: str,
        descriptor: DeviceDescriptor,
        snapshot: dict,
        *,
        clock=time.monotonic,
    ):
        if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", session_id):
            raise ValueError("非法会话路径")
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"{session_id}.partial"
        self.path.mkdir(exist_ok=False)
        self.clock, self.last_flush = clock, clock()
        self.descriptor, self.count = descriptor, 0
        self.durable_count = 0
        self.finalized = False
        self.manifest = {
            "schema_version": 1,
            "session_id": session_id,
            "descriptor": descriptor.model_dump(),
            "snapshot": snapshot,
            "state": "recording",
            "sample_count": 0,
            "sample_encoding": "little-endian float64, sample-major interleaved",
        }
        self.files = {
            name: (self.path / name).open("wb")
            for name in ("samples.bin", "timestamps.bin", "events.jsonl", "blocks.jsonl")
        }
        _atomic_json(self.path / "manifest.json", self.manifest)

    def append(self, batch: SampleBatch) -> None:
        if (
            batch.session_id != self.manifest["session_id"]
            or batch.first_sample_index != self.count
        ):
            raise ValueError("记录会话或样本顺序不一致")
        if len(batch.eeg) != len(self.descriptor.channels):
            raise ValueError("记录通道数不一致")
        for marker in batch.markers:
            for request in self.manifest.get("marker_requests", []):
                if (
                    request["requested_at"] == marker.requested_at
                    and request["value"] == marker.value
                ):
                    request["sample_index"] = marker.sample_index
                    break
        values = [value for sample in zip(*batch.eeg, strict=True) for value in sample]
        raw = struct.pack(f"<{len(values)}d", *values)
        timestamps = struct.pack(f"<{batch.sample_count}d", *batch.timestamps)
        events = b"".join(
            (json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            for event in [
                *[{"type": "marker", **m.model_dump(exclude_none=True)} for m in batch.markers],
                *[{"type": "gap", **g} for g in batch.gaps],
            ]
        )
        chunks = {"samples.bin": raw, "timestamps.bin": timestamps, "events.jsonl": events}
        block = {"first_sample_index": self.count, "sample_count": batch.sample_count, "files": {}}
        for name, content in chunks.items():
            file = self.files[name]
            block["files"][name] = {
                "offset": file.tell(),
                "length": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            file.write(content)
        self.files["blocks.jsonl"].write((json.dumps(block) + "\n").encode())
        self.count += batch.sample_count
        if self.clock() - self.last_flush >= 1:
            self.flush()

    def flush(self) -> None:
        for file in self.files.values():
            file.flush()
            os.fsync(file.fileno())
        self.durable_count = self.count
        self.last_flush = self.clock()

    def record_marker_request(self, value: float, requested_at: float, event=None) -> None:
        request = {"value": value, "requested_at": requested_at, "sample_index": None}
        if event is not None:
            request["event"] = event
        self.manifest.setdefault("marker_requests", []).append(request)
        _atomic_json(self.path / "manifest.json", self.manifest)

    def record_pause(self, duration_seconds: float) -> None:
        pauses = self.manifest.setdefault("pauses", [])
        if pauses and pauses[-1]["sample_index"] == self.count:
            duration_seconds += pauses.pop()["duration_seconds"]
        pauses.append(RecordingPause(
            sample_index=self.count, duration_seconds=duration_seconds,
        ).model_dump())
        _atomic_json(self.path / "manifest.json", self.manifest)

    def _close(self):
        try:
            self.flush()
        finally:
            for file in self.files.values():
                file.close()

    def finalize(self) -> RecordingSummary:
        if not self.count:
            raise ValueError("零样本记录不能完成")
        self._close()
        self.manifest.update(state="completed", sample_count=self.count)
        _atomic_json(self.path / "manifest.json", self.manifest)
        destination = self.path.with_suffix("")
        self.path.rename(destination)
        self.path = destination
        result = recover_recording(self.path)
        if result.summary is None:
            raise ValueError("完成记录校验失败")
        self.finalized = True
        return result.summary

    def abort(self, reason: str) -> None:
        try:
            if not all(file.closed for file in self.files.values()):
                self._close()
        finally:
            self.manifest.update(state="interrupted", sample_count=self.count, error=reason)
            _atomic_json(self.path / "manifest.json", self.manifest)


def recover_recording(path: Path) -> RecoveryResult:
    manifest = json.loads((path / "manifest.json").read_text("utf-8"))
    descriptor = DeviceDescriptor.model_validate(manifest["descriptor"])
    count = 0
    offsets = {name: 0 for name in ("samples.bin", "timestamps.bin", "events.jsonl")}
    valid = True
    with ExitStack() as stack:
        blocks = stack.enter_context((path / "blocks.jsonl").open("rb"))
        files = {name: stack.enter_context((path / name).open("rb")) for name in offsets}
        for line in blocks:
            try:
                block = json.loads(line)
                if block["first_sample_index"] != count or block["sample_count"] <= 0:
                    raise ValueError("非连续块")
                for name, offset in offsets.items():
                    part = block["files"][name]
                    length = part["length"]
                    if part["offset"] != offset or type(length) is not int or length < 0:
                        raise ValueError("非法偏移")
                    # Offsets are contiguous, so each open stream is already positioned here.
                    raw = files[name].read(length) if length else b""
                    digest = hashlib.sha256(raw).hexdigest() if length else _EMPTY_HASH
                    if len(raw) != length or digest != part["sha256"]:
                        raise ValueError("块不完整")
                if (
                    block["files"]["samples.bin"]["length"]
                    != block["sample_count"] * len(descriptor.channels) * 8
                ):
                    raise ValueError("样本长度不一致")
                if block["files"]["timestamps.bin"]["length"] != block["sample_count"] * 8:
                    raise ValueError("时间戳长度不一致")
                for name in offsets:
                    offsets[name] += block["files"][name]["length"]
                count += block["sample_count"]
            except (ValueError, KeyError, TypeError):
                valid = False
                break
    valid = valid and all((path / name).stat().st_size == size for name, size in offsets.items())
    complete = (
        valid
        and count > 0
        and manifest["state"] == "completed"
        and manifest["sample_count"] == count
        and path.suffix != ".partial"
    )
    summary = (
        RecordingSummary(
            session_id=manifest["session_id"],
            path=path,
            sample_count=count,
            duration_seconds=count / descriptor.sample_rate_hz,
            size_bytes=sum(p.stat().st_size for p in path.iterdir() if p.is_file()),
            source_type=descriptor.source_type,
        )
        if complete
        else None
    )
    return RecoveryResult(
        session_id=manifest["session_id"],
        state="completed" if complete else "interrupted",
        valid_sample_count=count,
        summary=summary,
        error_code=None if complete else "incomplete_recording",
    )
