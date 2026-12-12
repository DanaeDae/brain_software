import json
import struct

import pytest
from pydantic import ValidationError

from eeg_backend.acquisition.recording import RecordingWriter, recover_recording
from eeg_backend.domain.acquisition import ChannelDescription, DeviceDescriptor, SampleBatch


def descriptor(source_type="synthetic"):
    return DeviceDescriptor(
        source_type=source_type,
        device_identity={"adapter": "brainflow_synthetic"},
        channels=[ChannelDescription(id="a", name="A"), ChannelDescription(id="b", name="B")],
        sample_rate_hz=2,
        timestamp_source="sdk_host",
    )


def samples(index=0):
    return SampleBatch(
        session_id="record-1",
        batch_sequence=index // 2,
        first_sample_index=index,
        sample_count=2,
        timestamps=[1 + index / 2, 1.5 + index / 2],
        eeg=[[10, 20], [100, 200]],
    )


def writer(tmp_path, **kwargs):
    return RecordingWriter(tmp_path, "record-1", descriptor(), {}, **kwargs)


@pytest.mark.parametrize(
    "eeg",
    [[[1.0]], [[float("nan"), 1.0]]],
    ids=["mismatched-dimensions", "non-finite-values"],
)
def test_batch_rejects_invalid_samples(eeg):
    with pytest.raises(ValidationError):
        SampleBatch.model_validate(samples().model_dump() | {"eeg": eeg})


def test_roundtrip_channel_order_and_units(tmp_path):
    w = writer(tmp_path)
    w.append(samples())
    result = w.finalize()
    assert struct.unpack("<4d", (result.path / "samples.bin").read_bytes()) == (10, 100, 20, 200)
    manifest = json.loads((result.path / "manifest.json").read_text("utf-8"))
    assert manifest["descriptor"]["channels"][0]["unit"] == "µV"
    assert result.sample_count == 2
    assert result.duration_seconds == 1


def test_partial_tail_is_not_counted(tmp_path):
    w = writer(tmp_path)
    w.append(samples())
    w.flush()
    w.append(samples(2))
    w.abort("crash")
    path = w.path / "samples.bin"
    path.write_bytes(path.read_bytes()[:-1])
    assert recover_recording(w.path).valid_sample_count == 2


def test_checksum_mismatch_rejected(tmp_path):
    w = writer(tmp_path)
    w.append(samples())
    result = w.finalize()
    path = result.path / "samples.bin"
    raw = bytearray(path.read_bytes())
    raw[0] ^= 1
    path.write_bytes(raw)
    recovered = recover_recording(result.path)
    assert recovered.state == "interrupted"
    assert recovered.valid_sample_count == 0
    assert recovered.summary is None


def test_finalize_is_recoverable_before_db_commit(tmp_path):
    w = writer(tmp_path)
    w.append(samples())
    result = w.finalize()
    recovered = recover_recording(result.path)
    assert recovered.state == "completed"
    assert recovered.summary.sample_count == 2


def test_ab32_test_source_survives_finalization_and_recovery(tmp_path):
    w = RecordingWriter(tmp_path, "record-1", descriptor("ab32_test"), {})
    w.append(samples())

    summary = w.finalize()

    assert summary.source_type == "ab32_test"
    assert recover_recording(summary.path).summary.source_type == "ab32_test"


def test_fsync_interval_at_most_one_second(tmp_path):
    clock = [0.0]
    w = writer(tmp_path, clock=lambda: clock[0])
    w.append(samples())
    clock[0] = 1.0
    w.append(samples(2))
    assert len((w.path / "blocks.jsonl").read_text("utf-8").splitlines()) == 2
    w.abort("test")


def test_zero_samples_not_completed(tmp_path):
    w = writer(tmp_path)
    with pytest.raises(ValueError):
        w.finalize()
    w.abort("empty")


def test_disk_write_error_keeps_diagnostic(tmp_path):
    w = writer(tmp_path)
    w.append(samples())
    w.abort("磁盘写入失败")
    assert json.loads((w.path / "manifest.json").read_text("utf-8"))["error"] == "磁盘写入失败"


def test_recovery_file_opens_do_not_grow_with_batch_count(tmp_path, monkeypatch):
    from pathlib import Path

    w = writer(tmp_path)
    for i in range(20):
        w.append(samples(i * 2))
    result = w.finalize()
    opens = []
    original = Path.open

    def tracked(path, *args, **kwargs):
        if path.name in {"samples.bin", "timestamps.bin", "events.jsonl"}:
            opens.append(path.name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracked)
    assert recover_recording(result.path).valid_sample_count == 40
    assert len(opens) <= 3
