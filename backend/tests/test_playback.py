import json
import struct
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient
from playback_fixture import CONFIGURATIONS, seed_playback_examinations
from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.acquisition.preview_filters import apply_capture_filters
from eeg_backend.acquisition.recording import RecordingWriter
from eeg_backend.application.auth import create_user
from eeg_backend.application.playback import _read_window
from eeg_backend.domain.acquisition import DeviceDescriptor, PreviewFilterSettings, SampleBatch
from eeg_backend.domain.exports import ExportLimits, ExportSource
from eeg_backend.exports.reader import inspect_record
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import AcquisitionSession, Examination
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


@pytest.fixture
def setup(tmp_path, request):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "demo", "Demo123456")
    configurations = getattr(request, "param", CONFIGURATIONS[:1])
    assert seed_playback_examinations(settings, "demo", configurations=configurations) == len(
        configurations
    )
    engine = build_engine(settings)
    with Session(engine) as db:
        rows = list(db.scalars(select(Examination).order_by(Examination.channel_count)))
        assert all(row.eeg_number.startswith("SIMPLAY-") for row in rows)
        records = [(r.patient_id, r.id, r.storage_key) for r in rows]
    engine.dispose()
    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert client.post(
            "/api/auth/login", json={"username": "demo", "password": "Demo123456"},
        ).status_code == 200
        yield settings, client, records


def url(record):
    return f"/api/patients/{record[0]}/records/{record[1]}/playback"


def test_binary_samples_match_legacy_json(setup):
    _, client, records = setup
    path = url(records[0]) + "/samples"
    params = {"start_sample": 22480, "count": 30}
    response = client.get(path, params={**params, "format": "binary"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["cache-control"] == "no-store"
    size, = struct.unpack_from("<I", response.content)
    metadata = json.loads(response.content[4:4 + size])
    offset = (4 + size + 7) // 8 * 8
    payload = np.frombuffer(response.content, "<f8", offset=offset)
    assert metadata.pop("channel_count") == 8
    assert {**metadata, "eeg": payload.reshape(8, 20).tolist()} == client.get(
        path, params=params,
    ).json()


def test_first_playback_reads_signal_and_timestamps_once(setup, monkeypatch):
    _, client, records = setup
    original = Path.open
    opened = []

    def track(path, *args, **kwargs):
        if path.name in {"samples.bin", "timestamps.bin"}:
            opened.append(path.name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track)
    assert client.get(url(records[0])).status_code == 200
    assert sorted(opened) == ["samples.bin", "timestamps.bin"]


@pytest.mark.parametrize("setup", [CONFIGURATIONS], indirect=True, ids=["all-channel-counts"])
def test_legacy_metadata_and_exact_sample_windows(setup):
    settings, client, records = setup
    assert seed_playback_examinations(settings, "demo") == 0
    for record, channels, rate, gain, seconds in zip(
        records, [8, 16, 32], [250, 500, 1000], [8, 12, 24], [90, 180, 60], strict=True
    ):
        response = client.get(url(record))
        assert response.status_code == 200, response.text
        meta = response.json()
        assert meta["descriptor"]["source_type"] == "synthetic"
        assert len(meta["descriptor"]["channels"]) == channels
        assert meta["descriptor"]["sample_rate_hz"] == rate
        assert meta["gain"] == gain
        assert meta["preview_filters_active"] is False
        assert meta["sample_count"] == seconds * rate
        timestamps = settings.data_dir / "records" / record[2] / "timestamps.bin"
        assert meta["first_timestamp"] == np.fromfile(timestamps, dtype="<f8", count=1)[0]
        start = meta["sample_count"] - 5
        result = client.get(url(record) + "/samples", params={"start_sample": start, "count": 10})
        assert result.status_code == 200
        tail = result.json()
        assert tail["first_sample_index"] == start
        assert tail["sample_count"] == 5
        assert len(tail["eeg"]) == channels
        assert all(len(row) == 5 for row in tail["eeg"])
        assert (
            tail
            == client.get(
                url(record) + "/samples", params={"start_sample": start, "count": 10}
            ).json()
        )
        assert (
            client.get(
                url(record) + "/samples", params={"start_sample": -1, "count": 1}
            ).status_code
            == 422
        )
        assert (
            client.get(
                url(record) + "/samples", params={"start_sample": 0, "count": rate * 20 + 1}
            ).status_code
            == 422
        )
        assert (
            client.get(
                url(record) + "/samples", params={"start_sample": rate * seconds, "count": 1}
            ).status_code
            == 422
        )


@pytest.mark.parametrize(
    ("notch", "cutoffs", "order"), [
        ("narrow50", "both", None), ("power50", None, None),
        ("off", "both", None), ("off", None, None), ("power50", "both", 1), ("off", "both", 3),
        ("off", "low", 2), ("off", "high", None),
    ]
)
def test_playback_uses_saved_preview_filters_without_rewriting_samples(
    setup, notch, cutoffs, order,
):
    settings, client, records = setup
    record = records[0]
    path = settings.data_dir / "records" / record[2] / "samples.bin"
    raw = path.read_bytes()
    channels, rate = 8, 250
    original = np.frombuffer(raw, dtype="<f8").reshape(-1, channels).T
    filters = {"notch": notch}
    if cutoffs in {"both", "low"}:
        filters["low_hz"] = 0.5
    if cutoffs in {"both", "high"}:
        filters["high_hz"] = 70
    if order is not None:
        filters["bandpass_order"] = order
    filter_active = notch != "off" or cutoffs is not None
    expected = original
    if filter_active:
        expected = original.astype(np.float32).astype(np.float64, order="C")
        config = PreviewFilterSettings.model_validate(filters)
        for channel in expected:
            apply_capture_filters(channel, rate, config)
        expected = expected.astype(np.float32)
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            examination = db.get(Examination, record[1])
            session = db.get(AcquisitionSession, examination.acquisition_session_id)
            session.snapshot = {**session.snapshot, "preview_filters": filters}
            db.commit()
    finally:
        engine.dispose()

    response = client.get(url(record))
    assert response.status_code == 200, response.text
    assert response.json()["preview_filters_active"] is filter_active
    for start, count in [(0, 3), (24 * rate, 3 * rate), (original.shape[1] - 5, 10)]:
        end = min(start + count, original.shape[1])
        response = client.get(
            url(record) + "/samples", params={"start_sample": start, "count": count}
        )
        assert response.status_code == 200, response.text
        window = response.json()
        assert window["first_sample_index"] == start
        assert window["sample_count"] == end - start
        if not filter_active:
            np.testing.assert_array_equal(window["eeg"], expected[:, start:end])
        else:
            np.testing.assert_allclose(window["eeg"], expected[:, start:end], rtol=0, atol=0.002)
    assert path.read_bytes() == raw


def test_filtered_samples_are_identical_across_display_window_boundaries(setup):
    settings, client, records = setup
    record = records[0]
    rate = 250
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            examination = db.get(Examination, record[1])
            session = db.get(AcquisitionSession, examination.acquisition_session_id)
            session.snapshot = {**session.snapshot, "preview_filters": {
                "notch": "power50", "low_hz": 0.16, "high_hz": 15, "bandpass_order": 1,
            }}
            db.commit()
    finally:
        engine.dispose()

    def samples(first, seconds):
        response = client.get(
            url(record) + "/samples", params={"start_sample": first, "count": seconds * rate}
        )
        assert response.status_code == 200
        return np.asarray(response.json()["eeg"])

    with patch(
        "eeg_backend.application.playback.apply_capture_filters", wraps=apply_capture_filters
    ) as filter_channel:
        left = samples(0, 20)
        right = samples(20 * rate, 20)
        initial_calls = filter_channel.call_count
        across = samples(15 * rate, 15)
        assert filter_channel.call_count == initial_calls
    joined = np.concatenate((left[:, -5 * rate:], right[:, :10 * rate]), axis=1)
    np.testing.assert_array_equal(joined, across)


def test_playback_filters_dc_offset_across_blocks_and_resets_at_capture_pause(tmp_path):
    rate = 500
    pause = 45 * rate
    times = np.arange(55 * rate) / rate
    samples = 2 * np.sin(2 * np.pi * 8 * times)
    samples[:pause] -= 4000
    times[pause:] += 3
    filters = {"notch": "power50", "low_hz": 0.16, "high_hz": 15, "bandpass_order": 1}
    snapshot = {"patient_id": "test", "preview_filters": filters}
    descriptor = DeviceDescriptor(
        source_type="ab32_test", device_identity={"name": "demo"},
        sample_rate_hz=rate, timestamp_source="host_receive",
        channels=[{"id": "CH1", "name": "Fz", "unit": "µV"}],
    )
    writer = RecordingWriter(tmp_path, "test", descriptor, snapshot)
    for sequence, (start, end) in enumerate(((0, pause), (pause, len(samples)))):
        if sequence:
            writer.record_pause(3)
        writer.append(SampleBatch(
            session_id="test", batch_sequence=sequence, first_sample_index=start,
            sample_count=end - start, timestamps=times[start:end].tolist(),
            eeg=[samples[start:end].tolist()],
        ))
    writer.finalize()
    scan = inspect_record(
        ExportSource(
            record_id=1, patient_id="test", session_id="test", recording_dir=writer.path,
            source_type="ab32_test",
        ),
        ExportLimits(), lambda *_: None, lambda: False,
    )

    first = 39 * rate
    waveform = _read_window(scan, snapshot, first, 8 * rate, filtered=True)[0]
    assert np.max(np.abs(waveform[:pause - first])) < 3
    expected_after_pause = samples[pause:].astype(np.float32).astype(np.float64)
    apply_capture_filters(expected_after_pause, rate, PreviewFilterSettings.model_validate(filters))
    np.testing.assert_array_equal(
        waveform[pause - first:], expected_after_pause[:2 * rate].astype(np.float32),
    )


def test_authorization_and_changed_record(setup):
    settings, client, records = setup
    record = records[0]
    assert client.get(url(record)).status_code == 200
    create_user(settings, "other", "Other123456")
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "other", "password": "Other123456"})
    assert client.get(url(record)).status_code == 200
    assert client.get(url(record).removesuffix("/playback")).status_code == 200
    assert (
        client.get(url(record) + "/samples", params={"start_sample": 0, "count": 1}).status_code
        == 200
    )
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
    path = settings.data_dir / "records" / record[2] / "samples.bin"
    with path.open("r+b") as file:
        file.write(b"BROKEN!!")
    assert client.get(url(record)).status_code == 409


@pytest.mark.parametrize("format", ["edf", "bdf"])
def test_standard_export_independent_readback(setup, tmp_path, format):
    import edfio

    from eeg_backend.application.exports import ExportManager
    from eeg_backend.domain.exports import ExportLimits
    from eeg_backend.exports.writer import convert_record

    settings, _, records = setup
    engine = build_engine(settings)
    manager = ExportManager(engine, settings)
    try:
        source = manager._source(1, records[0][0], records[0][1])
        output = tmp_path / f"readback.{format}"
        convert_record(
            source,
            format,
            output,
            limits=ExportLimits(),
            report=lambda *a: None,
            cancelled=lambda: False,
        )
        data = (edfio.read_edf if format == "edf" else edfio.read_bdf)(output)
        assert len(data.signals) == 8
        assert data.duration == 90
        assert all(s.sampling_frequency == 250 for s in data.signals)
    finally:
        manager.shutdown()
        engine.dispose()


def test_deleted_and_unsafe_records_are_rejected(setup):
    from eeg_backend.infrastructure.persistence.models import Patient

    settings, client, records = setup
    engine = build_engine(settings)
    record = records[0]
    with Session(engine) as db:
        row = db.get(Examination, record[1])
        original = row.storage_key
        row.storage_key = "../../outside"
        db.commit()
    assert client.get(url(record)).status_code == 409
    with Session(engine) as db:
        row = db.get(Examination, record[1])
        row.storage_key = original
        db.get(Patient, record[0]).deleted_at = 1
        db.commit()
    assert client.get(url(record)).status_code == 404
    engine.dispose()


def test_fft_at_cursor_selects_saved_filter_or_original_without_changing_recording(setup):
    settings, client, records = setup
    record = records[0]
    path = settings.data_dir / "records" / record[2] / "samples.bin"
    original_bytes = path.read_bytes()
    client_url = url(record) + "/fft"
    assert client.get(client_url, params={"end_sample": 25}).json()["amplitudes"] is None
    params = {"end_sample": 2000}
    raw = client.get(client_url, params={**params, "source": "raw"}).json()
    assert raw["end_sample"] == 2000
    assert raw["window_size"] == 256
    assert raw["amplitudes"] == client.get(client_url, params=params).json()["amplitudes"]
    samples = np.frombuffer(original_bytes, "<f8").reshape(-1, 8)[1744:2000, 0]
    centered = samples - samples.mean()
    harmonic = np.exp(-2j * np.pi * 10 * np.arange(256) / 256)
    expected = abs(np.dot(centered * np.hamming(256), harmonic)) / 128
    assert raw["amplitudes"][0][10] == pytest.approx(expected, abs=0.0001)

    engine = build_engine(settings)
    with Session(engine) as db:
        examination = db.get(Examination, record[1])
        session = db.get(AcquisitionSession, examination.acquisition_session_id)
        session.snapshot = {**session.snapshot, "preview_filters": {
            "notch": "narrow50", "low_hz": 2, "high_hz": 8, "bandpass_order": 3,
        }}
        db.commit()
    engine.dispose()
    assert client.get(client_url, params=params).json()["amplitudes"] != raw["amplitudes"]
    assert client.get(client_url, params={**params, "source": "raw"}).json() == raw
    assert client.get(client_url, params={"end_sample": 100_000}).status_code == 422
    assert path.read_bytes() == original_bytes
