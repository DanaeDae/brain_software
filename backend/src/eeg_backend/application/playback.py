"""Authorized, bounded playback of immutable completed internal recordings."""

import threading
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from itertools import pairwise
from operator import attrgetter, itemgetter

import numpy as np
from brainflow.exit_codes import BrainFlowError

from eeg_backend.acquisition.preview_filters import (
    DISPLAY_SECONDS,
    PROCESSING_SECONDS,
    active_preview_filter_settings,
    apply_capture_filters,
    validate_preview_filter_rate,
)
from eeg_backend.acquisition.spectrum import (
    SpectrumSource,
    SpectrumWindow,
    amplitude_spectrum,
    fft_window_size,
)
from eeg_backend.application.patients import get_record, patient_detail
from eeg_backend.domain.acquisition import INTERNAL_RECORD_SOURCES
from eeg_backend.domain.exports import ExportError, ExportLimits, ExportSource
from eeg_backend.domain.patients import PatientError
from eeg_backend.exports.reader import fingerprint, inspect_record
from eeg_backend.infrastructure.persistence.models import AcquisitionSession

_cache = OrderedDict()
# Keep enough recent display and FFT blocks for seeks without retaining a long recording.
_filtered_blocks = OrderedDict()
_FILTERED_BLOCK_CACHE_SIZE = 6
_lock = threading.Lock()
_pause_position = attrgetter("sample_index")
_gap_position = itemgetter("sample_index")


def inspect_playback_record(db, settings, patient_id, record_id):
    patient_detail(db, patient_id)
    record = get_record(db, patient_id, record_id)
    session = (
        db.get(AcquisitionSession, record.acquisition_session_id)
        if record.acquisition_session_id
        else None
    )
    if (
        session is None
        or session.state != "completed"
        or record.source_type not in INTERNAL_RECORD_SOURCES
    ):
        raise PatientError(409, "此记录暂不支持回放，请选择已完成的原始采集记录")
    root = settings.data_dir.expanduser().resolve() / "records"
    path = root / record.storage_key
    if not record.storage_key or path.is_absolute() and not path.is_relative_to(root):
        raise PatientError(409, "记录文件不可访问")
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise PatientError(409, "记录文件不可访问")
    source = ExportSource(
        record_id=record.id,
        patient_id=patient_id,
        session_id=session.id,
        recording_dir=path,
        recording_patient_id=(session.snapshot or {}).get("_transfer_recording_patient_id"),
        source_type=record.source_type,
    )
    try:
        before = fingerprint(path)
        key = (str(path.resolve()), session.id, patient_id, source.source_type)
        with _lock:
            cached = _cache.get(key)
            if cached is not None and cached.fingerprints == before:
                _cache.move_to_end(key)
                return record, session, cached
        scan = inspect_record(source, ExportLimits(), lambda *args: None, lambda: False)
        if len(scan.descriptor.channels) > 64 or scan.descriptor.sample_rate_hz > 1000:
            raise PatientError(409, "此记录的采样参数暂不支持回放")
        if (
            len(scan.descriptor.channels) != record.channel_count
            or scan.descriptor.sample_rate_hz != record.sample_rate
            or scan.sample_count != session.sample_count
        ):
            raise PatientError(409, "检查参数与原始记录不一致")
        with _lock:
            _cache[key] = scan
            _cache.move_to_end(key)
            while len(_cache) > 16:
                _cache.popitem(last=False)
        return record, session, scan
    except (ExportError, OSError, ValueError):
        raise PatientError(409, "原始记录完整性检查失败，请检查文件") from None


def playback_metadata(db, settings, owner_id, patient_id, record_id):
    record, session, scan = inspect_playback_record(db, settings, patient_id, record_id)
    snapshot = session.snapshot or {}
    try:
        filters_active = active_preview_filter_settings(snapshot) is not None
    except ValueError:
        raise PatientError(409, "记录的采集滤波设置无效，无法回放") from None
    return {
        "record_id": record.id,
        "patient_name": patient_detail(db, patient_id).name,
        "eeg_number": record.eeg_number,
        "descriptor": scan.descriptor.model_dump(),
        "gain": snapshot.get("gain"),
        "preview_filters_active": filters_active,
        "sample_count": scan.sample_count,
        "first_timestamp": scan.first_timestamp,
        "duration_seconds": scan.sample_count / scan.descriptor.sample_rate_hz,
        "missing_sample_count": sum(gap["missing_sample_count"] for gap in scan.gaps),
    }


def playback_window(db, settings, owner_id, patient_id, record_id, start_sample, count, *,
                    binary=False):
    _, session, scan = inspect_playback_record(db, settings, patient_id, record_id)
    sample_rate = scan.descriptor.sample_rate_hz
    if (
        start_sample < 0
        or start_sample >= scan.sample_count
        or not 1 <= count <= sample_rate * DISPLAY_SECONDS
    ):
        raise PatientError(422, "回放位置或读取时长超出范围")
    count = min(count, scan.sample_count - start_sample)
    eeg = _read_window(scan, session.snapshot or {}, start_sample, count, filtered=True)
    window = {"first_sample_index": start_sample, "sample_count": count,
              "eeg": eeg if binary else eeg.tolist()}
    end = start_sample + count
    first_gap = bisect_left(scan.gaps, start_sample, key=_gap_position)
    end_gap = bisect_left(scan.gaps, end, key=_gap_position)
    breaks = {_gap_position(gap) for gap in scan.gaps[first_gap:end_gap]}
    first_pause = bisect_left(scan.pauses, start_sample, key=_pause_position)
    find_end_pause = bisect_right if end == scan.sample_count else bisect_left
    end_pause = find_end_pause(scan.pauses, end, key=_pause_position)
    pauses = scan.pauses[first_pause:end_pause]
    if first_pause:
        window["paused_seconds_before"] = sum(
            pause.duration_seconds for pause in scan.pauses[:first_pause] if pause.sample_index > 0
        )
    if pauses:
        window["pauses"] = [pause.model_dump() for pause in pauses]
        breaks.update(pause.sample_index for pause in pauses if 0 < pause.sample_index < end)
    if breaks:
        window["break_samples"] = sorted(breaks)
    return window


def playback_spectrum(db, settings, patient_id, record_id, end_sample, source: SpectrumSource):
    _, session, scan = inspect_playback_record(db, settings, patient_id, record_id)
    if end_sample > scan.sample_count:
        raise PatientError(422, "频谱位置超出记录范围")
    size = fft_window_size(scan.descriptor.sample_rate_hz)
    gap_index = bisect_left(scan.gaps, end_sample, key=_gap_position)
    last_gap = scan.gaps[gap_index - 1]["sample_index"] if gap_index else 0
    pause_index = bisect_left(scan.pauses, end_sample, key=_pause_position)
    if pause_index:
        last_gap = max(last_gap, scan.pauses[pause_index - 1].sample_index)
    window = SpectrumWindow(end_sample, size, last_gap)
    amplitudes = None
    if window.ready:
        eeg = _read_window(
            scan, session.snapshot or {}, window.start, size, filtered=source == "filtered",
        )
        amplitudes = amplitude_spectrum(eeg, size)
    result = {"end_sample": end_sample, "window_size": size, "amplitudes": amplitudes}
    if last_gap:
        result["continuity_start"] = last_gap
    return result


def _read_window(scan, snapshot, start_sample, count, *, filtered: bool):
    sample_rate = scan.descriptor.sample_rate_hz
    try:
        settings = active_preview_filter_settings(snapshot) if filtered else None
        if settings is not None:
            validate_preview_filter_rate(settings, sample_rate)
    except ValueError:
        raise PatientError(409, "记录的采集滤波设置无效，无法回放") from None

    end = start_sample + count
    if settings is None:
        return _read_samples(scan, start_sample, end)

    result = np.zeros((len(scan.descriptor.channels), count), dtype=np.float64)
    try:
        for region_start, region_end in _playback_regions(scan, start_sample, end):
            begin, stop = max(start_sample, region_start), min(end, region_end)
            if begin < stop:
                _filter_region(
                    result[:, begin - start_sample:stop - start_sample],
                    scan, settings, region_start, region_end, begin, stop,
                )
        result = result.astype("<f4")
        if not np.isfinite(result).all():
            raise ValueError("non-finite filtered samples")
    except (BrainFlowError, ValueError):
        raise PatientError(409, "回放滤波失败，请重新打开检查") from None
    # Cached blocks still belong to the exact files inspected for this request.
    try:
        if fingerprint(scan.source.recording_dir) != scan.fingerprints:
            raise ValueError("record changed")
    except (OSError, ValueError, ExportError):
        raise PatientError(409, "记录读取失败，请重新打开检查") from None
    return result


def _playback_regions(scan, start, end):
    boundaries = {0, scan.sample_count}
    for breaks, position in ((scan.gaps, _gap_position), (scan.pauses, _pause_position)):
        previous = max(0, bisect_right(breaks, start, key=position) - 1)
        following = bisect_left(breaks, end, key=position)
        boundaries.update(position(item) for item in breaks[previous:following + 1])
    return pairwise(sorted(boundaries))


def _filter_region(result, scan, settings, region_start, region_end, begin, end):
    rate = scan.descriptor.sample_rate_hz
    block_size = DISPLAY_SECONDS * rate
    overlap = (PROCESSING_SECONDS - DISPLAY_SECONDS) * rate
    first_block = max(0, (begin - region_start - overlap) // block_size)
    # Anchor processing to the recording, so changing a display window or
    # seeking returns the same filtered value for a sample.
    for start in range(region_start + first_block * block_size, end, block_size):
        next_block = start + block_size
        block_end = min(region_end, next_block + overlap)
        left, right = max(begin, start), min(end, block_end)
        # Both filtered blocks include these samples. Transition between their
        # results within the overlap, without blending across a real data break.
        block = _filtered_block(scan, settings, region_start, region_end, start, block_end)
        positions = np.arange(left, right)
        weight = np.ones_like(positions, dtype=np.float64)
        if start > region_start:
            weight *= np.minimum(1, (positions - start) / overlap)
        if next_block < region_end:
            weight *= np.minimum(1, (next_block + overlap - positions) / overlap)
        result[:, left - begin:right - begin] += block[:, left - start:right - start] * weight


def _filtered_block(scan, settings, region_start, region_end, start, end):
    key = (
        scan.source.recording_dir, tuple(scan.fingerprints.items()),
        tuple(settings.model_dump().items()), region_start, region_end, start, end,
    )
    with _lock:
        cached = _filtered_blocks.get(key)
        if cached is not None:
            _filtered_blocks.move_to_end(key)
            return cached

    rate = scan.descriptor.sample_rate_hz
    read_start = max(region_start, start - PROCESSING_SECONDS * rate)
    read_end = min(region_end, end + (PROCESSING_SECONDS - DISPLAY_SECONDS) * rate)
    eeg = _read_samples(scan, read_start, read_end).astype(np.float32)
    eeg = eeg.astype(np.float64, order="C")
    for channel in eeg:
        # Internal windows start near the local DC level, so filter
        # initialization does not turn the input offset into a step.
        baseline = channel[0] if read_start > region_start else 0
        channel -= baseline
        apply_capture_filters(channel, rate, settings)
        if settings.low_hz is None:
            channel += baseline  # Low-pass and notch filters retain the DC component.

    block = eeg[:, start - read_start:end - read_start].copy()
    with _lock:
        _filtered_blocks[key] = block
        _filtered_blocks.move_to_end(key)
        while len(_filtered_blocks) > _FILTERED_BLOCK_CACHE_SIZE:
            _filtered_blocks.popitem(last=False)
    return block


def _read_samples(scan, start, end):
    channels = len(scan.descriptor.channels)
    byte_count = (end - start) * channels * 8
    try:
        with (scan.source.recording_dir / "samples.bin").open("rb") as file:
            file.seek(start * channels * 8)
            raw = file.read(byte_count)
        if (
            len(raw) != byte_count
            or fingerprint(scan.source.recording_dir) != scan.fingerprints
        ):
            raise ValueError("record changed")
        eeg = np.frombuffer(raw, dtype="<f8").reshape(-1, channels).T
        if not np.isfinite(eeg).all():
            raise ValueError("invalid samples")
    except (OSError, ValueError, ExportError):
        raise PatientError(409, "记录读取失败，请重新打开检查") from None
    return eeg
