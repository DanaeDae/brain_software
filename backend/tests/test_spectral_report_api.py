import json
import re
import time
from uuid import uuid4

import numpy as np
import pytest
from capture_fixture import CaptureFixtureAdapter, install_capture_fixture
from fastapi.testclient import TestClient
from playback_fixture import seed_playback_examinations
from sqlalchemy.orm import Session
from test_acquisition_sessions import prepare_ready, setup, stop_and_wait  # noqa: F401

from eeg_backend.application.spectral_reports import allocate_report_number
from eeg_backend.domain.acquisition import PreviewFilterSettings
from eeg_backend.domain.settings import MONTAGE_ELECTRODES
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import IdentityConfiguration, IdentitySequence
from eeg_backend.main import create_app
from eeg_backend.reports.analysis import analyze
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


class ReportCaptureAdapter(CaptureFixtureAdapter):
    def _elapsed_samples(self):
        return 20 * self.rate


class LongReportCaptureAdapter(CaptureFixtureAdapter):
    def _elapsed_samples(self):
        return 306 * self.rate

    def read_batch(self):
        batch = super().read_batch()
        if batch is None:
            return None
        first = batch.first_sample_index
        seconds = np.arange(first, first + batch.sample_count) / self.rate
        tone = np.sin(2 * np.pi * 10 * seconds)
        channels = [40 * tone for _ in batch.eeg]
        channels[0] = np.where(seconds < 2, 500, 40) * tone
        channels[-1] = np.where((seconds >= 302) & (seconds < 303), 500, 40) * tone
        return batch.model_copy(update={"eeg": [values.tolist() for values in channels]})


def test_default_report_uses_whole_session_and_channel_batches(setup, monkeypatch):  # noqa: F811
    manager, request, _, settings = setup
    monkeypatch.setattr("eeg_backend.reports.welch.fit_threshold", lambda *args: 300)
    # Exercise channel batching on a modest fixture, with artifacts in different batches.
    monkeypatch.setattr("eeg_backend.application.spectral_reports.REPORT_SIGNAL_BATCH_BYTES", 2**21)
    install_capture_fixture(manager, adapter=LongReportCaptureAdapter)
    prepared = prepare_ready(manager, request.model_copy(update={"channel_count": 8}))
    manager.start(1, prepared.id)
    completed = stop_and_wait(manager, prepared.id, "completed")
    assert completed.sample_count == 306 * 250

    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert client.post("/api/auth/login", json={
            "username": "demo", "password": "Demo123456",
        }).status_code == 200
        [record] = client.get("/api/patients/records").json()["items"]
        path = f"/api/patients/{record['patient_id']}/records/{record['id']}"
        defaults = client.get(f"{path}/spectral-report-options").json()
        assert defaults["start_seconds"] == 0
        assert defaults["analysis_seconds"] == defaults["duration_limit_seconds"] == 306
        payload = {key: defaults[key] for key in (
            "start_seconds", "analysis_seconds", "channels", "window_seconds",
            "overlap_percent",
        )}
        for invalid_duration in (307, 1e308):
            invalid = {**payload, "request_id": str(uuid4()), "analysis_seconds": invalid_duration}
            assert client.post(f"{path}/spectral-reports", json=invalid).status_code == 422
        created = client.post(
            f"{path}/spectral-reports", json={**payload, "request_id": str(uuid4())},
        )
        assert created.status_code == 202, created.text
        job = f"/api/spectral-reports/{created.json()['id']}"
        for _ in range(200):
            result = client.get(job).json()
            if result["state"] != "pending":
                break
            time.sleep(0.05)
        assert result["state"] == "ready", result.get("message")
        report = result["report"]
        parameters = dict(report["parameters"])
        assert parameters["分析区间"] == "0–306 s"
        kept, rejected = map(int, parameters["有效 / 剔除窗口"].split(" / "))
        assert kept + rejected == 152
        assert kept > 120 and rejected > 0
        assert report["summary"][2]["absolute"] == pytest.approx(800, rel=0.05)


@pytest.mark.parametrize(("source_type", "source_label"), [
    ("ab32_test", "AB‑32 采集盒"), ("synthetic", None),
], ids=["ab32-capture", "legacy-record"])
def test_report_pdf_and_session_bound_download(setup, source_type, source_label):  # noqa: F811
    manager, request, _, settings = setup
    if source_type == "ab32_test":
        install_capture_fixture(manager, adapter=ReportCaptureAdapter)
        prepared = prepare_ready(manager, request.model_copy(update={
            "channel_count": 8, "preview_filters": PreviewFilterSettings(notch="power50"),
        }))
        manager.start(1, prepared.id)
        completed = stop_and_wait(manager, prepared.id, "completed")
        assert completed.sample_count == 20 * 250
    else:
        assert seed_playback_examinations(settings, "demo", configurations=((8, 250, 8, 20),)) == 1

    with TestClient(create_app(settings), headers=HEADERS) as client:
        credentials = {"username": "demo", "password": "Demo123456"}
        assert client.post("/api/auth/login", json=credentials).status_code == 200
        [record] = client.get("/api/patients/records").json()["items"]
        assert record["source_type"] == source_type
        path = f"/api/patients/{record['patient_id']}/records/{record['id']}"
        wrong_patient = f"/api/patients/{uuid4()}/records/{record['id']}"
        assert client.get(f"{wrong_patient}/spectral-report-options").status_code == 404
        options = client.get(f"{path}/spectral-report-options")
        assert options.status_code == 200, options.text
        values = options.json()
        expected_channels = (
            MONTAGE_ELECTRODES[:8] if source_type == "ab32_test"
            else ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "P3", "P4"]
        )
        assert values["channels"] == list(expected_channels)
        assert values["duration_seconds"] == 20
        assert values["source_label"] == source_label
        assert values["filters"]["notch"] == "50 Hz"
        assert values["filters"]["high_pass"] == "0.1 Hz"
        assert values["qc_method"] == "autoreject"
        assert "artifact_threshold_uv" not in values
        payload = {
            "request_id": str(uuid4()), "start_seconds": 5, "analysis_seconds": 10,
            "channels": values["channels"] if source_type == "ab32_test" else ["P4", "Fp1"],
            "window_seconds": 4,
            "overlap_percent": 50,
        }
        bad_time = {**payload, "start_seconds": 1e308}
        bad_channels = {**payload, "channels": ["Fpz", "Fpz"]}
        for invalid in (
            bad_time, bad_channels,
            {**payload, "window_seconds": 2},
            {**payload, "overlap_percent": 0},
            {**payload, "artifact_threshold_uv": 300},
            {**payload, "analysis_seconds": 3},
            # A 5–9 s subrange contains no full window on the record's 0, 2, 4… grid.
            {**payload, "analysis_seconds": 4},
        ):
            assert client.post(f"{path}/spectral-reports", json=invalid).status_code == 422
        created = client.post(f"{path}/spectral-reports", json=payload)
        assert created.status_code == 202, created.text
        assert created.json()["progress"] == 0
        job = f"/api/spectral-reports/{created.json()['id']}"
        retry = client.post(f"{path}/spectral-reports", json=payload)
        assert retry.status_code == 202 and retry.json()["id"] == created.json()["id"]
        mismatch = client.post(f"{path}/spectral-reports", json={**payload, "analysis_seconds": 11})
        assert mismatch.status_code == 409
        for _ in range(200):
            state = client.get(job).json()
            if state["state"] != "pending":
                break
            time.sleep(0.05)
        assert state["state"] == "ready", state.get("message")
        assert state["progress"] == 100
        report = state["report"]
        assert re.fullmatch(r"EEG-QAR-\d{8}-00001", report["number"])
        assert report["examination_number"] == record["eeg_number"]
        assert report["source_label"] == source_label
        assert len(report["summary"]) == 7
        assert dict(report["parameters"])["分析区间"] == "5–15 s"
        if source_type == "synthetic":
            [samples] = (settings.data_dir / "records").glob("*/samples.bin")
            data = np.fromfile(samples, dtype="<f8").reshape(-1, 8)
            expected = analyze(
                data[:, [7, 0]].T, 250, ["P4", "Fp1"], payload,
                analysis_slice=slice(5 * 250, 15 * 250),
            )
            assert report["regions"] == expected["regions"]
        for image in report["charts"].values():
            assert image.startswith("data:image/png;base64,")
        fields = {"institution": "测试医院", "comment": "脑电批注", "doctor": "陈医师"}
        for field in ("comment", "doctor"):
            assert client.post(f"{job}/pdf", json={**fields, field: "   "}).status_code == 422
        assert client.post(f"{job}/pdf", json={**fields, "comment": "脑" * 301}).status_code == 422
        pdf = client.post(f"{job}/pdf", json=fields)
        assert pdf.status_code == 200, pdf.text
        url = pdf.json()["url"]
        assert client.post(f"{job}/pdf", json=fields).json()["url"] == url
        download = client.get(url)
        assert download.status_code == 200
        assert download.headers["content-type"] == "application/pdf"
        assert download.headers["cache-control"] == "no-store"
        assert download.headers["content-disposition"].endswith(f'"{report["number"]}.pdf"')
        assert download.content.startswith(b"%PDF-")
        assert client.post("/api/auth/login", json=credentials).status_code == 200
        assert client.get(job).status_code == 404
        assert client.get(url).status_code == 404


def test_report_rejects_channel_order_mismatch(setup):  # noqa: F811
    _, _, _, settings = setup
    assert seed_playback_examinations(settings, "demo", configurations=((8, 250, 8, 5),)) == 1

    [manifest_path] = (settings.data_dir / "records").glob("*/manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    channels = manifest["descriptor"]["channels"]
    channels[0], channels[7] = channels[7], channels[0]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert client.post("/api/auth/login", json={
            "username": "demo", "password": "Demo123456",
        }).status_code == 200
        [record] = client.get("/api/patients/records").json()["items"]
        path = f"/api/patients/{record['patient_id']}/records/{record['id']}"
        options = client.get(f"{path}/spectral-report-options").json()
        payload = {
            "request_id": str(uuid4()), "start_seconds": 0, "analysis_seconds": 5,
            "channels": options["channels"], "window_seconds": 4,
            "overlap_percent": 50,
        }
        created = client.post(f"{path}/spectral-reports", json=payload)
        assert created.status_code == 202, created.text
        job = f"/api/spectral-reports/{created.json()['id']}"
        for _ in range(200):
            state = client.get(job).json()
            if state["state"] != "pending":
                break
            time.sleep(0.05)
        assert state["state"] == "failed"
        assert state["message"] == "检查参数与原始记录不一致，无法生成报告"


def test_report_number_naturally_expands_and_resets_by_beijing_date(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            configuration = db.get(IdentityConfiguration, 1)
            db.add(IdentitySequence(
                node_uid=configuration.node_uid, day="19700101", kind="R", next_value=99999,
            ))
            db.flush()
            assert allocate_report_number(db, 0) == "EEG-QAR-19700101-100000"
            assert allocate_report_number(db, 16 * 3600) == "EEG-QAR-19700102-00001"
            db.commit()
    finally:
        engine.dispose()
