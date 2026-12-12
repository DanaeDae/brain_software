import io
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
from sqlalchemy import text

from eeg_backend.application.auth import create_user
from eeg_backend.domain.audit import AuditEvent
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.diagnostics import DiagnosticWriter
from eeg_backend.runtime.settings import Settings

ROOT = "/api/admin/diagnostics"
CONTEXT = {"product": "aible-digital-eeg", "protocol": 1, "instance_id": "test", "port": 8123}


def test_narrow_system_log_query_reuses_unchanged_segment_coverage(tmp_path, monkeypatch):
    from eeg_backend.application import diagnostics

    now = datetime.now().astimezone()
    old = now - timedelta(days=2)
    writer = DiagnosticWriter(tmp_path, "a" * 32, "0.1.0", clock=lambda: old)
    writer.record("backend_ready")
    writer.close()
    original = diagnostics.parse_event
    parsed = []

    def track(line, source):
        parsed.append(source)
        return original(line, source)

    monkeypatch.setattr(diagnostics, "parse_event", track)
    start = now - timedelta(minutes=1)
    prior = diagnostics.DiagnosticScan(tmp_path, start, now).query(None, None, 1, 20)
    assert prior["total"] == 0 and prior["coverage_from"] == old.isoformat()
    assert diagnostics.DiagnosticScan(tmp_path, start, now).query(None, None, 1, 20) == prior
    assert parsed == ["backend"]

    file, = tmp_path.glob("*.jsonl")
    with file.open("ab") as stream:
        stream.write(b"malformed\n")
    changed = diagnostics.DiagnosticScan(tmp_path, start, now).query(None, None, 1, 20)
    assert changed["missing_sources"] == ["backend"]
    assert changed["coverage_from"] == prior["coverage_from"]


def test_all_logs_merges_pages_and_exports_both_sources(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "operator", "Operator123")
    create_user(settings, "doctor", "DoctorTest123")
    engine = build_engine(settings)
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET role = 'admin' WHERE username = 'operator'"))
    engine.dispose()
    now = datetime.now().astimezone() - timedelta(minutes=5)
    writer = DiagnosticWriter(tmp_path / "logs", "a" * 32, "0.1.0", clock=lambda: now)
    writer.record("backend_ready")
    writer.close()
    root = "/api/admin/logs"
    params = {
        "from": (now - timedelta(minutes=1)).isoformat(),
        "to": (now + timedelta(minutes=1)).isoformat(),
    }
    with TestClient(create_app(settings), headers={"X-EEG-Client": "desktop"}) as client:
        assert client.get(root + "/events", params=params).status_code == 401
        for username, password in [("doctor", "DoctorTest123"), ("operator", "Operator123")]:
            assert client.post("/api/auth/login", json={
                "username": username, "password": password,
            }).status_code == 200
            if username == "doctor":
                assert client.get(root + "/bundle", params=params).status_code == 403
        store = client.app.state.audit.store
        for difference in (-10, 10, 60):
            store.append(AuditEvent(
                uuid4().hex, now.astimezone(UTC) + timedelta(seconds=difference), "account",
                "=audit-example", "local", "patient.list", "patient", "", "success",
            ))
        for page, kind in enumerate(("behavior", "system", "behavior"), 1):
            response = client.get(root + "/events", params={**params, "page_size": 1, "page": page})
            assert response.status_code == 200
            assert response.json()["total"] == 3
            assert [row["kind"] for row in response.json()["items"]] == [kind]
        response = client.get(root + "/bundle", params=params)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        with ZipFile(io.BytesIO(response.content)) as bundle:
            assert set(bundle.namelist()) == {"eeg-audit.csv", "events.jsonl", "manifest.json"}
            csv = bundle.read("eeg-audit.csv").decode("utf-8-sig")
            assert csv.count("'=audit-example") == 2
            assert json.loads(bundle.read("events.jsonl"))["event_code"] == "backend_ready"


def test_doctor_cannot_query_or_export(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "doctor", "DoctorTest123")
    app = create_app(settings, desktop_context=CONTEXT)
    with TestClient(app, headers={"X-EEG-Client": "desktop"}) as client:
        assert client.get(ROOT + "/events").status_code == 401
        response = client.post(
            "/api/auth/login", json={"username": "doctor", "password": "DoctorTest123"}
        )
        assert response.status_code == 200
        for endpoint in ("/events", "/bundle"):
            assert client.get(ROOT + endpoint).status_code == 403


def test_bundle_keeps_context_and_omits_untrusted_content(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "operator", "Operator123")
    engine = build_engine(settings)
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET role = 'admin' WHERE username = 'operator'"))
    engine.dispose()
    now = datetime.now().astimezone()
    writer = DiagnosticWriter(tmp_path / "logs", "a" * 32, "0.1.0", clock=lambda: now)
    writer.record("backend_ready")
    writer.close()
    build = {"id": "b" * 64, "git_revision": "c" * 40}
    writer = DiagnosticWriter(
        tmp_path / "logs", "d" * 32, "0.1.0", clock=lambda: now,
        build={**build, "source_directory": "sensitive"},
    )
    writer.record(
        "acquisition_read_timeout", token="sensitive",
        fault={
            "stage": "read_samples", "exception_type": "TimeoutError", "message": "sensitive",
            "frames": [
                {"file": "/sensitive/absolute.py", "function": "read", "line": 7},
                {"file": "eeg_backend/acquisition/worker.py", "function": "read", "line": 80,
                 "locals": {"password": "sensitive"}},
            ],
        },
    )
    writer.record(
        "acquisition_ended", end_reason="read_timeout", save_result="failed",
        received_samples=0, saved_samples=0, recording_finalized=False, index_committed=False,
    )
    writer.close()
    client_event = {
        "schema_version": 1,
        "occurred_at": now.isoformat(),
        "version": "0.1.0",
        "level": "error",
        "source": "client",
        "event_code": "backend_exited",
        "run_id": "a" * 32,
        "details": {"exit_code": 1},
    }
    client_segment = tmp_path / "logs" / f"client-{now.date().isoformat()}-000000.jsonl"
    client_segment.write_text(json.dumps(client_event) + "\n", encoding="utf-8")
    segment = next((tmp_path / "logs").glob("backend-*.jsonl"))
    with segment.open("ab") as stream:
        stream.write(b'{"unsafe":"sensitive"}\n{"half":')
    (tmp_path / "backend.log").write_text("sensitive")
    params = {
        "from": (now - timedelta(minutes=1)).isoformat(),
        "to": (now + timedelta(minutes=1)).isoformat(),
    }
    app = create_app(settings, desktop_context=CONTEXT)
    with TestClient(app, headers={"X-EEG-Client": "desktop"}) as client:
        response = client.post(
            "/api/auth/login", json={"username": "operator", "password": "Operator123"}
        )
        assert response.status_code == 200
        result = client.get(
            ROOT + "/events", params={**params, "level": "error", "source": "backend"}
        )
        assert result.status_code == 200
        assert result.json()["total"] == 1
        result = client.get(ROOT + "/bundle", params=params)
        assert result.status_code == 200
        with ZipFile(io.BytesIO(result.content)) as bundle:
            lines = bundle.read("events.jsonl").decode().splitlines()
            events = {row["event_code"]: row for row in map(json.loads, lines)}
            assert set(events) == {
                "backend_ready",
                "acquisition_read_timeout",
                "acquisition_ended",
                "backend_exited",
            }
            assert events["acquisition_read_timeout"]["details"]["fault"] == {
                "stage": "read_samples", "exception_type": "TimeoutError",
                "frames": [
                    {"file": "eeg_backend/acquisition/worker.py", "function": "read", "line": 80},
                ],
            }
            assert events["acquisition_ended"]["details"] == {
                "end_reason": "read_timeout", "save_result": "failed", "received_samples": 0,
                "saved_samples": 0, "recording_finalized": False, "index_committed": False,
            }
            assert events["acquisition_ended"]["build"] == build
            assert all("sensitive" not in line for line in lines)
            manifest = json.loads(bundle.read("manifest.json"))
            assert manifest["builds"] == [build]
            assert manifest["missing_sources"] == ["backend"]


def test_performance_fields_survive_bundle_with_legacy_events(tmp_path):
    from eeg_backend.application.diagnostics import DiagnosticScan

    now = datetime.now(UTC)
    writer = DiagnosticWriter(tmp_path, "a" * 32, "1.0.0", clock=lambda: now)
    writer.record("backend_ready")
    writer.record(
        "acquisition_ended", first_sample_ms=0, save_ms=32, device_missing_samples=3,
        preview_skipped_batches=2, patient_name="sensitive", elapsed_ms=123,
    )
    writer.record("export_completed", elapsed_ms=42, execution_ms=-1, export_diagnostic_id="b" * 32)
    writer.close()
    scan = DiagnosticScan(tmp_path, now - timedelta(seconds=1), now + timedelta(seconds=1))
    with ZipFile(io.BytesIO(scan.bundle("1.0.0"))) as bundle:
        events = [json.loads(line) for line in bundle.read("events.jsonl").splitlines()]
    assert [event["details"] for event in events] == [
        {}, {"first_sample_ms": 0, "save_ms": 32, "device_missing_samples": 3,
             "preview_skipped_batches": 2},
        {"elapsed_ms": 42, "export_diagnostic_id": "b" * 32},
    ]


def test_browser_performance_only_accepts_bounded_authenticated_summaries(tmp_path):
    from eeg_backend.application.diagnostics import DiagnosticScan

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "doctor", "DoctorTest123")
    writer = DiagnosticWriter(tmp_path / "logs", "a" * 32, "1.0.0")
    app = create_app(settings, diagnostic_writer=writer)
    origin = "http://localhost:5173"
    path = "/api/diagnostics/performance"
    value = {"operation": "playback_first_frame", "elapsed_ms": 21}
    now = datetime.now(UTC)
    with TestClient(app, headers={"X-EEG-Client": "desktop", "Origin": origin}) as client:
        assert client.post(path, json=value).status_code == 401
        assert client.post("/api/auth/login", json={
            "username": "doctor", "password": "DoctorTest123",
        }).status_code == 200
        response = client.post(path, json=value, headers={"Origin": "https://other.example"})
        assert response.status_code == 403
        assert client.post(path, json={**value, "name": "sensitive"}).status_code == 422
        assert client.post(path, json={**value, "elapsed_ms": True}).status_code == 422
        admission = {
            "operation": "export_admission", "elapsed_ms": 21, "retry_count": 0,
            "outcome": "accepted", "export_diagnostic_id": "b" * 32,
        }
        assert client.post(path, json=admission).status_code == 422
        assert client.post(path, json={"value": "x" * 1024}).status_code == 413
        assert client.post(path, json=value).status_code == 204
        assert client.get(ROOT + "/bundle").status_code == 403
    writer.close()
    scan = DiagnosticScan(tmp_path / "logs", now, datetime.now(UTC) + timedelta(seconds=1))
    assert [event["details"] for _, event in scan.rows()
            if event["event_code"] == "browser_performance"] == [value]


def test_linux_readiness_timing_is_recorded_only_after_first_success(tmp_path):
    from time import monotonic

    from eeg_backend.application.diagnostics import DiagnosticScan

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    writer = DiagnosticWriter(tmp_path / "logs", "a" * 32, "1.0.0")
    now = datetime.now(UTC)
    app = create_app(settings, diagnostic_writer=writer, health_timing_started=monotonic())
    with TestClient(app) as client:
        assert client.get("/api/heartbeat").status_code == 200
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").status_code == 200
    writer.close()
    scan = DiagnosticScan(tmp_path / "logs", now, datetime.now(UTC) + timedelta(seconds=1))
    ready = [event for _, event in scan.rows() if event["event_code"] == "backend_ready"]
    assert len(ready) == 1
    assert ready[0]["details"]["elapsed_ms"] >= 0


def test_performance_rate_limit_bounds_sessions_and_rolls_over(monkeypatch):
    from eeg_backend.api import diagnostics

    now = [10]
    monkeypatch.setattr(diagnostics, "monotonic", lambda: now[0])
    limit = diagnostics.PerformanceRateLimit()
    for session in ("a", "b", "c", "d"):
        assert all(limit.admit(session) for _ in range(60))
        assert not limit.admit(session)
    assert not limit.admit("new")
    now[0] += 60
    assert limit.admit("new")
