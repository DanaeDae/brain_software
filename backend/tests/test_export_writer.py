from datetime import datetime, timedelta, timezone

import edfio
import numpy as np
import pyedflib
import pytest
from export_support import START, make_record

from eeg_backend.domain.exports import ExportError, ExportLimits
from eeg_backend.exports.writer import convert_record, read_start


def convert(source, root, fmt="edf", **options):
    return convert_record(
        source,
        fmt,
        root / f"result.{fmt}",
        limits=options.pop("limits", ExportLimits()),
        report=options.pop("report", lambda *_: None),
        cancelled=options.pop("cancelled", lambda: False),
        **options,
    )


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
@pytest.mark.parametrize("n", [1, 249, 250, 251, 449935])
def test_nonsecond_tail_has_exact_samples(tmp_path, fmt, n):
    source = make_record(tmp_path / "source", n)
    result = convert(source, tmp_path, fmt)
    with pyedflib.EdfReader(str(result.path)) as reader:
        assert reader.getNSamples().tolist() == [n, n]
        assert reader.getSampleFrequencies().tolist() == [250, 250]
        assert reader.file_duration == pytest.approx(n / 250)
        assert [reader.getPhysicalDimension(i) for i in range(2)] == ["uV", "uV"]
        expected_start = datetime.fromtimestamp(START, timezone(timedelta(hours=8))).replace(
            tzinfo=None
        )
        assert abs((read_start(reader) - expected_start).total_seconds()) < 1e-4
        original = np.fromfile(source.recording_dir / "samples.bin", dtype="<f8").reshape(-1, 2)
        for ch in range(2):
            step = (reader.getPhysicalMaximum(ch) - reader.getPhysicalMinimum(ch)) / (
                reader.getDigitalMaximum(ch) - reader.getDigitalMinimum(ch)
            )
            assert np.max(np.abs(reader.readSignal(ch) - original[:, ch])) <= step / 2 + 1e-9
    other = (edfio.read_edf if fmt == "edf" else edfio.read_bdf)(result.path)
    assert other.starttime.hour == 7
    assert other.starttime.microsecond == 123400
    assert [len(signal.data) for signal in other.signals] == [n, n]
    assert [signal.sampling_frequency for signal in other.signals] == [250, 250]


def test_cross_block_channel_order(tmp_path):
    source = make_record(tmp_path / "source", 2501)
    result = convert(source, tmp_path, limits=ExportLimits(block_bytes=64))
    with pyedflib.EdfReader(str(result.path)) as reader:
        assert reader.readSignal(0)[0] == pytest.approx(0, abs=0.01)
        assert reader.readSignal(1)[0] == pytest.approx(75, abs=0.01)
        assert reader.getNSamples().tolist() == [2501, 2501]


def test_native_decimal_header_parser_ulp_difference(tmp_path):
    source = make_record(tmp_path / "source", 251, constant=-24.6974)
    result = convert(source, tmp_path)
    with pyedflib.EdfReader(str(result.path)) as reader:
        assert reader.getPhysicalMinimum(0) == pytest.approx(-25.6974, abs=1e-12)


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
@pytest.mark.parametrize("offset", [-25300.01, 25300.01])
def test_eight_character_physical_bounds_preserve_samples(tmp_path, fmt, offset):
    source = make_record(tmp_path / "source", 251, offset=offset)

    result = convert(source, tmp_path, fmt)

    original = np.fromfile(source.recording_dir / "samples.bin", dtype="<f8").reshape(-1, 2)
    exported = (edfio.read_edf if fmt == "edf" else edfio.read_bdf)(result.path)
    for index, signal in enumerate(exported.signals):
        lower, upper = signal.physical_range
        assert lower <= original[:, index].min() <= original[:, index].max() <= upper
        digital_min, digital_max = signal.digital_range
        step = (upper - lower) / (digital_max - digital_min)
        np.testing.assert_allclose(signal.data, original[:, index], atol=step / 2 + 1e-9, rtol=0)


def test_source_hash_mismatch(tmp_path):
    source = make_record(tmp_path / "source", 251)
    path = source.recording_dir / "samples.bin"
    raw = bytearray(path.read_bytes())
    raw[0] ^= 1
    path.write_bytes(raw)
    with pytest.raises(ExportError):
        convert(source, tmp_path)
    assert not (tmp_path / "result.edf").exists()


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_ab32_test_derivative_identifies_the_signal_source(tmp_path, fmt):
    source = make_record(tmp_path / "source", 251, source_type="ab32_test")

    result = convert(source, tmp_path, fmt)

    assert result.filename == f"AB32-TEST-{source.session_id}.{fmt}"
    with pyedflib.EdfReader(str(result.path)) as reader:
        assert reader.getRecordingAdditional() == "AB32_TEST"
        assert "AB32_TEST" in reader.readAnnotations()[2].tolist()
        assert reader.getNSamples().tolist() == [251, 251]


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
@pytest.mark.parametrize(
    "source_type,marker", [("synthetic", "SYNTHETIC"), ("ab32_test", "AB32_TEST")],
)
def test_derivative_uses_examination_number_and_retains_separate_source(
    tmp_path, fmt, source_type, marker,
):
    from test_export_annotations import decode

    source = make_record(tmp_path / "source", 251, source_type=source_type)
    source.eeg_number = "EX-20261118-0001"
    result = convert(source, tmp_path, fmt)
    assert result.filename == f"EX-20261118-0001.{fmt}"
    with pyedflib.EdfReader(str(result.path)) as reader:
        assert reader.getAdmincode() == "EX-20261118-0001"
        assert reader.getRecordingAdditional() == marker
        metadata = decode(reader.readAnnotations()[2], "M")[0]
        assert metadata["examination_code"] == "EX-20261118-0001"
        assert metadata["source_type"] == source_type


def test_export_cannot_relabel_an_ab32_test_manifest_as_synthetic(tmp_path):
    source = make_record(tmp_path / "source", 251, source_type="ab32_test")
    relabelled = source.model_copy(update={"source_type": "synthetic"})

    with pytest.raises(ExportError, match="内部采集记录") as error:
        convert(relabelled, tmp_path)

    assert error.value.code == "integrity_failed"
    assert not (tmp_path / "result.edf").exists()


def test_imported_patient_mapping_preserves_immutable_raw_record(tmp_path):
    source = make_record(tmp_path / "source", 251)
    manifest = (source.recording_dir / "manifest.json").read_bytes()
    mapped = source.model_copy(
        update={
            "patient_id": "target-local-patient-key",
            "recording_patient_id": source.patient_id,
        }
    )
    result = convert(mapped, tmp_path)
    assert result.path.is_file()
    assert (source.recording_dir / "manifest.json").read_bytes() == manifest


def test_reported_gap_rejected(tmp_path):
    source = make_record(
        tmp_path / "source", 251, gaps=[{"first_sample_index": 1, "sample_count": 2}]
    )
    with pytest.raises(ExportError):
        convert(source, tmp_path)


def test_source_changed_before_publish(tmp_path):
    import os

    source = make_record(tmp_path / "source", 251)
    changed = []

    def report(stage, value):
        if stage == "verifying" and not changed:
            path = source.recording_dir / "samples.bin"
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
            changed.append(True)

    with pytest.raises(ExportError):
        convert(source, tmp_path, report=report)
    assert not (tmp_path / "result.edf").exists()


def test_cancel_removes_derived_only(tmp_path):
    from eeg_backend.domain.exports import ExportCancelled

    source = make_record(tmp_path / "source", 251)
    with pytest.raises(ExportCancelled):
        convert(source, tmp_path, cancelled=lambda: True)
    assert (source.recording_dir / "manifest.json").is_file()
    assert not list(tmp_path.glob("result*"))
