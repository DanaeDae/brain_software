import json
from datetime import UTC, datetime


def test_rotation_and_safe_fields(tmp_path):
    from eeg_backend.runtime.diagnostics import DiagnosticWriter

    old = tmp_path / "backend-2026-10-01-000000.jsonl"
    old.write_text("{}\n")
    writer = DiagnosticWriter(
        tmp_path,
        "a" * 32,
        "1.0.0",
        segment_bytes=340,
        source_bytes=680,
        clock=lambda: datetime(2026, 11, 12, tzinfo=UTC),
    )
    for _ in range(8):
        writer.record("backend_ready", token="private-value", path="/private/path")
    writer.close()
    assert not old.exists()
    files = list(tmp_path.glob("*.jsonl"))
    assert 0 < sum(p.stat().st_size for p in files) <= 680
    for path in files:
        for line in path.read_text().splitlines():
            assert json.loads(line)["event_code"] == "backend_ready"
            assert "private" not in line


def test_unwritable_directory_does_not_raise(tmp_path):
    from eeg_backend.runtime.diagnostics import DiagnosticWriter

    bad_dir = tmp_path / "not-a-directory"
    bad_dir.touch()
    writer = DiagnosticWriter(bad_dir, "a" * 32, "1.0.0")
    writer.record("backend_ready")
    writer.close()


def test_box_status_samples_successes_and_records_each_failure(tmp_path, monkeypatch):
    from eeg_backend.runtime import diagnostics

    seconds = 0
    monkeypatch.setattr(diagnostics, "monotonic", lambda: seconds)
    writer = diagnostics.DiagnosticWriter(tmp_path, "a" * 32, "1.0.0")
    try:
        writer.record("acquisition_box_status", device_id=1, reason="success")
        seconds = 5
        writer.record("acquisition_box_status", device_id=1, reason="success")
        writer.record("acquisition_box_status", device_id=1, reason="timeout")
        writer.record("acquisition_box_status", device_id=1, reason="timeout")
        writer.record(
            "acquisition_box_status", device_id=1,
            reason="success", battery_reason="invalid_battery",
        )
        writer.record("acquisition_box_status", device_id=2, reason="success")
        seconds = 3599
        writer.record("acquisition_box_status", device_id=1, reason="success")
        seconds = 3600
        writer.record("acquisition_box_status", device_id=1, reason="success")
    finally:
        writer.close()

    events = [
        json.loads(line)["details"]
        for path in tmp_path.glob("backend-*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert events == [
        {"device_id": 1, "reason": "success"},
        {"device_id": 1, "reason": "timeout"},
        {"device_id": 1, "reason": "timeout"},
        {"device_id": 1, "reason": "success", "battery_reason": "invalid_battery"},
        {"device_id": 2, "reason": "success"},
        {"device_id": 1, "reason": "success"},
    ]


def test_box_diagnostics_sample_each_operation_and_device_independently(tmp_path, monkeypatch):
    from eeg_backend.runtime import diagnostics

    seconds = 0
    monkeypatch.setattr(diagnostics, "monotonic", lambda: seconds)
    writer = diagnostics.DiagnosticWriter(tmp_path, "a" * 32, "1.0.0")
    battery = "acquisition_box_battery_diagnostic"
    other = "acquisition_box_diagnostic"
    try:
        writer.record(battery, operation="battery", device_id=1, reason="success")
        writer.record(other, operation="overview", device_id=1, reason="success")
        writer.record(other, operation="tcp_status", device_id=1, reason="success")
        seconds = 5
        writer.record(battery, operation="battery", device_id=1, reason="success")
        writer.record(other, operation="overview", device_id=1, reason="success")
        writer.record(other, operation="tcp_status", device_id=1, reason="success")
        writer.record(battery, operation="battery", device_id=2, reason="success")
        for _ in range(2):
            writer.record(battery, operation="battery", device_id=1, reason="invalid_battery")
            writer.record(other, operation="overview", device_id=1, reason="timeout")
        seconds = 3600
        writer.record(battery, operation="battery", device_id=1, reason="success")
        writer.record(other, operation="overview", device_id=1, reason="success")
    finally:
        writer.close()

    details = [
        json.loads(line)["details"]
        for path in tmp_path.glob("backend-*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert [(row["operation"], row["device_id"], row["reason"]) for row in details] == [
        ("battery", 1, "success"),
        ("overview", 1, "success"),
        ("tcp_status", 1, "success"),
        ("battery", 2, "success"),
        ("battery", 1, "invalid_battery"),
        ("overview", 1, "timeout"),
        ("battery", 1, "invalid_battery"),
        ("overview", 1, "timeout"),
        ("battery", 1, "success"),
        ("overview", 1, "success"),
    ]


def test_queue_prefers_faults_and_final_results(tmp_path):
    from threading import Event

    from eeg_backend.runtime.diagnostics import DiagnosticWriter

    entered, release = Event(), Event()

    class SlowWriter(DiagnosticWriter):
        def _write(self, occurred, event):
            entered.set()
            assert release.wait(5)
            super()._write(occurred, event)

    writer = SlowWriter(tmp_path, "a" * 32, "1.0.0")
    try:
        writer.record("backend_ready")
        assert entered.wait(2)
        writer.record("acquisition_read_timeout")
        writer.record(
            "browser_performance", operation="export_save", export_diagnostic_id="d" * 32,
            outcome="failed", elapsed_ms=3,
        )
        for _ in range(255):
            writer.record("playback_loaded")
        writer.record("acquisition_box_status", device_id=1, reason="timeout")
        writer.record("acquisition_box_battery_diagnostic", operation="battery", reason="timeout")
        writer.record("acquisition_saved", save_result="saved")
    finally:
        release.set()
        writer.close()
    codes = [
        json.loads(line)["event_code"]
        for path in tmp_path.glob("*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert "acquisition_read_timeout" in codes
    assert "acquisition_box_status" in codes
    assert "acquisition_box_battery_diagnostic" in codes
    assert "acquisition_saved" in codes
    assert "browser_performance" in codes
    assert "backend_events_dropped" in codes


def test_startup_failure_leaves_safe_logs_for_manual_collection(tmp_path, monkeypatch):
    import pytest

    from eeg_backend.runtime.desktop import run_desktop
    from eeg_backend.runtime.settings import Settings

    run_id = "e" * 32
    data = tmp_path / "data"
    monkeypatch.setenv("EEG_DIAGNOSTIC_RUN_ID", run_id)
    with pytest.raises(FileNotFoundError):
        run_desktop(
            Settings(data_dir=data), data / "runtime" / "desktop.json", tmp_path / "missing"
        )
    lines = [
        line
        for log in (data / "logs").glob("backend-*.jsonl")
        for line in log.read_text().splitlines()
    ]
    events = {event["event_code"]: event for event in map(json.loads, lines)}
    assert events["backend_start_failed"]["details"]["stage"] == "frontend"
    assert events["backend_start_failed"]["details"]["elapsed_ms"] >= 0
    assert set(events["backend_start_failed"]["details"]) == {"stage", "elapsed_ms"}
    assert events["backend_start_failed"]["run_id"] == run_id
    assert not any(str(tmp_path) in line for line in lines)
