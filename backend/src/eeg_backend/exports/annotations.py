"""UTF-8-safe, bounded annotations with reassemblable metadata."""

import json
from dataclasses import dataclass

from eeg_backend.domain.exports import ExportError, ExportLimits, ExportSource
from eeg_backend.exports.reader import RecordScan

SOURCE_MARKERS = {"synthetic": "SYNTHETIC", "ab32_test": "AB32_TEST"}


@dataclass(frozen=True)
class ExportAnnotation:
    onset: float
    duration: float
    text: str


def _parts(text):
    result, current, size = [], "", 0
    for char in text:
        length = len(char.encode("utf-8"))
        if size + length > 18:
            result.append(current)
            current, size = "", 0
        current += char
        size += length
    if current:
        result.append(current)
    return result


def encode_annotations(source: ExportSource, scan: RecordScan, limits: ExportLimits):
    annotations = []
    text_bytes = 0

    def add(onset, text):
        nonlocal text_bytes
        size = len(text.encode("utf-8"))
        text_bytes += size
        if (
            size > 40
            or len(annotations) >= limits.max_annotations
            or text_bytes > limits.max_annotation_bytes
        ):
            raise ExportError("annotation_capacity", "标记或元信息超过标准文件导出容量")
        annotations.append(ExportAnnotation(float(onset), -1, text))

    def structured(kind, identity, onset, value):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        # Bound expansion before materializing fragments.
        if len(text.encode("utf-8")) > limits.max_annotation_bytes:
            raise ExportError("annotation_capacity", "标记或元信息超过导出限制")
        parts = _parts(text)
        if len(parts) > 999999 or identity > 999999:
            raise ExportError("annotation_capacity", "注释分段数量超过导出限制")
        for i, part in enumerate(parts, 1):
            add(onset, f"{kind}{identity:06d}:{i:06d}/{len(parts):06d}:{part}")

    add(0, SOURCE_MARKERS[source.source_type])
    structured(
        "M",
        1,
        0,
        {
            "patient_id": source.patient_id,
            "examination_code": source.eeg_number,
            "patient": source.patient,
            "device": source.device,
            "channels": [ch.name for ch in scan.descriptor.channels],
            "source_type": source.source_type,
            "timestamp_source": scan.descriptor.timestamp_source,
            "first_raw_timestamp": scan.first_timestamp,
            "start_precision_us": 100,
            "timezone": "UTC+08:00",
            "MetadataSnapshot": "export-time",
        },
    )
    for identity, marker in enumerate(scan.events, 1):
        onset = marker["sample_index"] / scan.descriptor.sample_rate_hz
        add(onset, f"MARKER={float(marker['value'])!r}")
        metadata = {key: marker.get(key) for key in ("value", "sample_index", "requested_at")}
        if marker.get("event"):
            metadata["event"] = marker["event"]
        structured("E", identity, onset, metadata)
    for gap in scan.gaps:
        onset = gap["sample_index"] / scan.descriptor.sample_rate_hz
        add(onset, f"AB32_MISSING_SAMPLES={gap['missing_sample_count']}")
    for pause in scan.pauses:
        onset = pause.sample_index / scan.descriptor.sample_rate_hz
        add(onset, f"ACQUISITION_PAUSE={pause.duration_seconds:.3f}s")
    for identity, request in enumerate(scan.requests, 1):
        if request.get("sample_index") is None:
            structured("R", identity, 0, {"status": "UNLOCATED", **request})
    return sorted(annotations, key=lambda item: item.onset)
