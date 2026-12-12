"""Cancellable integrity checks and bounded sample-major reads."""

import hashlib
import json
import math
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from eeg_backend.acquisition.recording import RECORD_FILES
from eeg_backend.domain.acquisition import DeviceDescriptor, RecordingPause
from eeg_backend.domain.exports import ExportCancelled, ExportError, ExportLimits, ExportSource


def check_cancelled(cancelled):
    if cancelled():
        raise ExportCancelled()


def integrity(message="原始记录完整性校验失败"):
    raise ExportError("integrity_failed", message)


def fingerprint(root: Path):
    result = {}
    if root.is_symlink() or not root.is_dir():
        integrity("原始记录目录不可访问")
    for name in RECORD_FILES:
        path = root / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != root.resolve():
            integrity("原始记录包含不可访问的文件")
        stat = path.stat()
        result[name] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    return result


@dataclass
class RecordScan:
    source: ExportSource
    descriptor: DeviceDescriptor
    sample_count: int
    first_timestamp: float
    ranges: list[tuple[float, float]]
    events: list[dict]
    gaps: list[dict]
    pauses: list[RecordingPause]
    requests: list[dict]
    fingerprints: dict


def iter_signal_blocks(scan: RecordScan, block_bytes=1024**2, *, start=0, stop=None):
    """Read a sample range from a verified recording in bounded blocks."""
    channels = len(scan.descriptor.channels)
    per = max(1, block_bytes // ((channels + 1) * 8))
    end = scan.sample_count if stop is None else stop
    if not 0 <= start <= end <= scan.sample_count:
        raise ValueError("原始记录读取范围无效")
    with (scan.source.recording_dir / "samples.bin").open("rb") as file:
        file.seek(start * channels * 8)
        remaining = end - start
        while remaining:
            n = min(per, remaining)
            raw = file.read(n * channels * 8)
            if len(raw) != n * channels * 8:
                integrity()
            yield np.frombuffer(raw, dtype="<f8").reshape(n, channels)
            remaining -= n


def inspect_record(source: ExportSource, limits: ExportLimits, report, cancelled) -> RecordScan:
    check_cancelled(cancelled)
    root = source.recording_dir
    before = fingerprint(root)
    if any(before[name][2] > limits.max_json_bytes for name in ("manifest.json", "events.jsonl")):
        raise ExportError("annotation_capacity", "记录元信息或标记过多，超过导出限制")
    try:
        manifest = json.loads((root / "manifest.json").read_text("utf-8"))
        descriptor = DeviceDescriptor.model_validate(manifest["descriptor"])
        n = manifest["sample_count"]
        if (
            manifest["state"] != "completed"
            or type(n) is not int
            or n <= 0
            or root.suffix == ".partial"
            or manifest["session_id"] != source.session_id
            or manifest.get("snapshot", {}).get("patient_id")
            != (source.recording_patient_id or source.patient_id)
            or descriptor.source_type != source.source_type
        ):
            integrity("仅支持已完成且匹配患者的内部采集记录")
        if any(
            ch.unit not in {"µV", "uV"} or ch.signal_type != "eeg" for ch in descriptor.channels
        ):
            integrity("当前导出仅支持单位为 µV 的 EEG 通道")
        first_timestamp, ranges = _scan_blocks(
            root, before, n, descriptor, limits, report, cancelled,
        )
        raw_pauses = manifest.get("pauses", [])
        if not isinstance(raw_pauses, list) or len(raw_pauses) > limits.max_annotations:
            raise ExportError("annotation_capacity", "记录标记数量超过导出限制")
        pauses = []
        for raw_pause in raw_pauses:
            check_cancelled(cancelled)
            pause = RecordingPause.model_validate(raw_pause)
            if (
                descriptor.source_type != "ab32_test" or pause.sample_index > n
                or (pauses and pause.sample_index <= pauses[-1].sample_index)
            ):
                integrity("采集暂停位置无效")
            pauses.append(pause)
        pause_positions = {pause.sample_index for pause in pauses}
        events, gaps = [], []
        with (root / "events.jsonl").open("r", encoding="utf-8") as file:
            for line in file:
                check_cancelled(cancelled)
                event = json.loads(line)
                kind = event.get("type")
                if kind == "marker":
                    _validate_marker(event, n, located=True)
                    events.append(event)
                elif kind == "gap" and descriptor.source_type == "ab32_test":
                    _validate_device_gap(event, n, gaps, pause_positions)
                    gaps.append(event)
                else:
                    integrity("记录包含数据缺口或尚不支持的事件")
                if len(events) + len(gaps) + len(pauses) > limits.max_annotations:
                    raise ExportError("annotation_capacity", "记录标记数量超过导出限制")
        requests = manifest.get("marker_requests", [])
        if not isinstance(requests, list) or len(requests) > limits.max_annotations:
            raise ExportError("annotation_capacity", "标记请求数量超过导出限制")
        for request in requests:
            _validate_marker(request, n, located=False)
        if fingerprint(root) != before:
            integrity("原始记录在校验期间发生变化")
        report("scanning", 1)
        return RecordScan(
            source, descriptor, n, first_timestamp, ranges, events, gaps, pauses, requests, before,
        )
    except ExportError:
        raise
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        raise ExportError("integrity_failed", "原始记录无法校验或读取") from error


def _validate_marker(marker, n, *, located):
    if not isinstance(marker, dict) or not math.isfinite(float(marker["value"])):
        integrity("标记值无效")
    index = marker.get("sample_index")
    if (located and index is None) or (
        index is not None and (type(index) is not int or not 0 <= index < n)
    ):
        integrity("标记样本位置无效")
    requested = marker.get("requested_at")
    if requested is not None and not math.isfinite(float(requested)):
        integrity("标记请求时间无效")


def _validate_device_gap(event, n, previous, pause_positions):
    index = event.get("sample_index")
    missing = event.get("missing_sample_count")
    if (
        event.get("reason") != "device_sample_gap"
        or type(index) is not int or not 0 <= index <= n
        or type(missing) is not int or not 1 <= missing < 2**32
    ):
        integrity("设备丢样位置或计数无效")
    if previous:
        prior = previous[-1]["sample_index"]
        # A partial frame on each side of a pause can share the packed sample index.
        if index < prior or (index == prior and index not in pause_positions):
            integrity("设备丢样位置或计数无效")


def _scan_blocks(root, before, n, descriptor, limits, report, cancelled):
    names = ("samples.bin", "timestamps.bin", "events.jsonl")
    channels = len(descriptor.channels)
    sample_width = channels * 8
    capacity = max(1, limits.block_bytes // (sample_width + 8))
    # Accumulate a bounded numeric chunk while checking hashes of the original file blocks.
    samples = np.empty((capacity, channels), dtype="<f8")
    times = np.empty(capacity, dtype="<f8")
    sample_bytes, time_bytes = memoryview(samples).cast("B"), memoryview(times).cast("B")
    lows, highs = np.full(channels, np.inf), np.full(channels, -np.inf)
    previous, first_timestamp, filled = -np.inf, None, 0
    # A single TCP read can carry several samples with the same receive time.
    ordered = np.less if (
        descriptor.source_type == "ab32_test" and descriptor.timestamp_source == "host_receive"
    ) else np.less_equal

    def summarize():
        nonlocal previous, first_timestamp
        signal, stamps = samples[:filled], times[:filled]
        if (
            not np.isfinite(signal).all()
            or not np.isfinite(stamps).all()
            or ordered(stamps[0], previous)
            or np.any(ordered(stamps[1:], stamps[:-1]))
        ):
            integrity("原始幅值或时间戳无效")
        if first_timestamp is None:
            first_timestamp = float(stamps[0])
        previous = stamps[-1]
        np.minimum(lows, signal.min(axis=0), out=lows)
        np.maximum(highs, signal.max(axis=0), out=highs)

    offsets = dict.fromkeys(names, 0)
    total = sum(before[name][2] for name in names)
    count = 0
    with ExitStack() as stack:
        files = {name: stack.enter_context((root / name).open("rb")) for name in names}
        index = stack.enter_context((root / "blocks.jsonl").open("rb"))
        while line := index.readline(limits.max_json_bytes + 1):
            check_cancelled(cancelled)
            if len(line) > limits.max_json_bytes:
                integrity()
            block = json.loads(line)
            size = block["sample_count"]
            if (
                type(size) is not int
                or size <= 0
                or block["first_sample_index"] != count
                or count + size > n
            ):
                integrity()
            for name in names:
                part = block["files"][name]
                length = part["length"]
                if (
                    type(length) is not int
                    or length < 0
                    or part["offset"] != offsets[name]
                    or offsets[name] + length > before[name][2]
                ):
                    integrity()
                offsets[name] += length
            if (
                block["files"][names[0]]["length"] != size * sample_width
                or block["files"][names[1]]["length"] != size * 8
            ):
                integrity()
            sample_digest, time_digest = hashlib.sha256(), hashlib.sha256()
            remaining = size
            while remaining:
                check_cancelled(cancelled)
                length = min(remaining, capacity - filled)
                end = filled + length
                signal = sample_bytes[filled * sample_width:end * sample_width]
                stamps = time_bytes[filled * 8:end * 8]
                if files[names[0]].readinto(signal) != len(signal):
                    integrity()
                if files[names[1]].readinto(stamps) != len(stamps):
                    integrity()
                sample_digest.update(signal)
                time_digest.update(stamps)
                filled = end
                remaining -= length
                if filled == capacity:
                    summarize()
                    filled = 0
            event_digest = hashlib.sha256()
            remaining = block["files"][names[2]]["length"]
            while remaining:
                check_cancelled(cancelled)
                raw = files[names[2]].read(min(remaining, limits.block_bytes))
                if not raw:
                    integrity()
                event_digest.update(raw)
                remaining -= len(raw)
            for name, digest in zip(names, (sample_digest, time_digest, event_digest), strict=True):
                if digest.hexdigest() != block["files"][name]["sha256"]:
                    integrity()
            count += size
            report("validating", sum(offsets.values()) / max(1, total))
    if count != n or any(offsets[name] != before[name][2] for name in names):
        integrity()
    if filled:
        summarize()
    return first_timestamp, list(zip(lows.tolist(), highs.tolist(), strict=True))
