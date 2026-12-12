from pathlib import Path

import numpy as np

from eeg_backend.acquisition.recording import RecordingWriter
from eeg_backend.domain.acquisition import ChannelDescription, DeviceDescriptor, SampleBatch
from eeg_backend.domain.exports import ExportSource

START = 1792710000.123456


def make_record(
    root: Path,
    n: int,
    fs=250,
    markers=(),
    patient=None,
    gaps=(),
    constant=None,
    *,
    source_type="synthetic",
    offset=0,
) -> ExportSource:
    descriptor = DeviceDescriptor(
        source_type=source_type,
        device_identity={"adapter": "brainflow_synthetic"},
        channels=[ChannelDescription(id=str(i), name=f"EEG {i + 1}") for i in range(2)],
        sample_rate_hz=fs,
        timestamp_source="sdk_host",
    )
    source = ExportSource(
        source_type=source_type,
        record_id=1,
        patient_id="202610230001",
        session_id="export-test",
        recording_dir=root / "export-test",
        patient=patient or {"name": "张三", "sex": "unknown", "birth_date": "2000-01-01"},
        device={"name": "模拟设备"},
    )
    writer = RecordingWriter(root, source.session_id, descriptor, {"patient_id": source.patient_id})
    for marker in markers:
        if marker.requested_at is not None:
            writer.record_marker_request(marker.value, marker.requested_at)
    for index in range(0, n, 1024):
        indices = np.arange(index, min(index + 1024, n))
        writer.append(
            SampleBatch(
                session_id=source.session_id,
                batch_sequence=index // 1024,
                first_sample_index=index,
                sample_count=len(indices),
                eeg=[
                    (
                        np.sin(indices / 100) * 100 + offset
                        if constant is None
                        else np.full(len(indices), constant)
                    ).tolist(),
                    (
                        np.cos(indices / 100) * 50 + 25 + offset
                        if constant is None
                        else np.full(len(indices), constant + 1)
                    ).tolist(),
                ],
                timestamps=(START + indices / fs).tolist(),
                markers=[
                    m
                    for m in markers
                    if m.sample_index is not None and index <= m.sample_index < index + len(indices)
                ],
                gaps=list(gaps) if index == 0 else [],
            )
        )
    writer.finalize()
    return source
