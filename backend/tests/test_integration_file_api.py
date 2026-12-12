# ruff: noqa: F811
"""Single-request file contract; every prior public business route is removed."""

import hashlib

import pytest
from fastapi.testclient import TestClient
from playback_fixture import seed_playback_examinations
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_integration import api, credential, enable_database, setup  # noqa: F401

from eeg_backend.infrastructure.persistence.models import Examination

FILE = "/integration/v1/files"


@pytest.fixture
def legacy_record(api):
    _, app, _, _ = api
    assert seed_playback_examinations(
        app.state.settings, "demo", configurations=((8, 250, 8, 1),),
    ) == 1


def test_public_surface_has_only_one_business_endpoint(api):
    _, app, _, _ = api
    routes = {
        (route.path, method)
        for route in app.state.integration.app.routes
        for method in route.methods
    }
    assert routes == {(FILE, "GET")}
    with TestClient(app.state.integration.app) as external:
        for path in [
            "/examinations",
            "/examinations/example",
            "/exports/example",
            "/exports/example/file",
        ]:
            assert external.get("/integration/v1" + path).status_code == 404
        assert external.post("/integration/v1/examinations/example/exports").status_code == 404


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_single_request_returns_standard_file(api, legacy_record, fmt):
    client, app, _, _ = api
    token = credential(client)["token"]
    enable_database(app.state.integration)
    with Session(app.state.engine) as db:
        code = db.scalar(select(Examination.eeg_number))
    with TestClient(app.state.integration.app) as external:
        response = external.get(
            FILE,
            params={"examination_code": code, "format": fmt},
            headers={"Authorization": "Bearer " + token},
        )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"0       " if fmt == "edf" else b"\xffBIOSEMI")
    assert int(response.headers["content-length"]) == len(response.content)
    assert response.headers["x-checksum-sha256"] == hashlib.sha256(response.content).hexdigest()
    assert response.headers["cache-control"] == "no-store"
    assert all(job.leases == 0 for job in app.state.exports.jobs.values())


def test_file_auth_validation_and_missing_record(api):
    client, app, _, _ = api
    token = credential(client)["token"]
    enable_database(app.state.integration)
    with TestClient(app.state.integration.app) as external:
        args = {"examination_code": "missing", "format": "edf"}
        assert external.get(FILE, params=args).status_code == 401
        headers = {"Authorization": "Bearer " + token}
        assert external.get(FILE, headers=headers).status_code == 422
        assert (
            external.get(FILE, params=args | {"format": "csv"}, headers=headers).status_code == 422
        )
        assert external.get(FILE, params=args, headers=headers).status_code == 404


@pytest.mark.parametrize("change", ["deactivate", "rotate", "expiry", "disable"])
def test_credential_changes_reject_requests(api, change):
    from eeg_backend.infrastructure.persistence.models import IntegrationClient

    client, app, _, _ = api
    item = credential(client)
    enable_database(app.state.integration)
    if change == "deactivate":
        client.put(f"/api/admin/integration/clients/{item['id']}/active", json={"active": False})
    elif change == "rotate":
        client.post(f"/api/admin/integration/clients/{item['id']}/rotate")
    elif change == "disable":
        from eeg_backend.infrastructure.persistence.models import IntegrationConfiguration

        with Session(app.state.engine) as db:
            db.get(IntegrationConfiguration, 1).enabled = False
            db.commit()
    else:
        with Session(app.state.engine) as db:
            db.get(IntegrationClient, item["id"]).expires_at = 1
            db.commit()
    with TestClient(app.state.integration.app) as external:
        response = external.get(
            FILE,
            params={"examination_code": "missing", "format": "edf"},
            headers={"Authorization": "Bearer " + item["token"]},
        )
    assert response.status_code == (503 if change == "disable" else 401)


@pytest.mark.parametrize(
    "change", ["patient_deleted", "record_deleted", "incomplete", "unsupported"]
)
def test_unavailable_records_are_rejected(api, legacy_record, change):
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession, Patient

    client, app, _, _ = api
    token = credential(client)["token"]
    enable_database(app.state.integration)
    with Session(app.state.engine) as db:
        record = db.scalar(select(Examination))
        code = record.eeg_number
        if change == "patient_deleted":
            db.get(Patient, record.patient_id).deleted_at = 1
        elif change == "record_deleted":
            record.deleted_at = 1
        elif change == "incomplete":
            db.get(AcquisitionSession, record.acquisition_session_id).state = "failed"
        else:
            record.source_type = "legacy"
        db.commit()
    with TestClient(app.state.integration.app) as external:
        response = external.get(
            FILE,
            params={"examination_code": code, "format": "edf"},
            headers={"Authorization": "Bearer " + token},
        )
    assert response.status_code == (409 if change == "unsupported" else 404)
    assert app.state.integration.downloads.acquire(False)
    assert app.state.integration.downloads.acquire(False)
    app.state.integration.downloads.release()
    app.state.integration.downloads.release()


def test_ab32_test_records_cannot_be_downloaded_through_integration(api):
    from test_acquisition_sessions import recorded

    client, app, manager, prepare = api
    recorded(manager, prepare)
    with Session(app.state.engine) as db:
        record = db.scalar(select(Examination))
        assert record.source_type == "ab32_test"
        code = record.eeg_number

    token = credential(client)["token"]
    enable_database(app.state.integration)
    with TestClient(app.state.integration.app) as external:
        response = external.get(
            FILE,
            params={"examination_code": code, "format": "edf"},
            headers={"Authorization": "Bearer " + token},
        )
    assert response.status_code == 404
    assert response.json()["code"] == "examination_not_found"


def test_wait_timeout_cancels_own_job_and_releases_slot(api, legacy_record):
    client, app, _, _ = api
    token = credential(client)["token"]
    enable_database(app.state.integration)
    app.state.exports.limits.timeout_seconds = 0.01
    with Session(app.state.engine) as db:
        code = db.scalar(select(Examination.eeg_number))
    with TestClient(app.state.integration.app) as external:
        response = external.get(
            FILE,
            params={"examination_code": code, "format": "edf"},
            headers={"Authorization": "Bearer " + token},
        )
    assert response.status_code == 504
    assert response.json()["code"] == "export_timeout"
    assert all(
        job.view.state not in ("validating", "scanning", "writing", "verifying")
        for job in app.state.exports.jobs.values()
    )
    assert app.state.integration.downloads.acquire(False)
    assert app.state.integration.downloads.acquire(False)
    app.state.integration.downloads.release()
    app.state.integration.downloads.release()


def test_wait_detects_asgi_disconnect_and_cancels_job(api, legacy_record, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from eeg_backend.domain.exports import ExportJobView

    client, app, _, _ = api
    item = credential(client)
    service = app.state.integration
    enable_database(service)
    with Session(app.state.engine) as db:
        record = db.scalar(select(Examination))
        code, record_id = record.eeg_number, record.id
    principal = service.authenticate(item["token"])
    view = ExportJobView(job_id="disconnect-test", record_id=record_id, format="edf")
    cancelled = []
    fake = SimpleNamespace(owner=1, namespace=principal.namespace, view=view)
    monkeypatch.setattr(service.exports, "jobs", {view.job_id: fake})
    monkeypatch.setattr(service.exports, "create", lambda *a, **kw: view)
    monkeypatch.setattr(service.exports, "get", lambda *a, **kw: view)
    monkeypatch.setattr(service.exports, "cancel", lambda *a, **kw: cancelled.append(True))
    monkeypatch.setattr(service.exports, "discard", lambda *a, **kw: None)
    monkeypatch.setattr(service, "cancel_external", lambda **kw: None)

    async def invoke():
        messages = []

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": FILE,
            "raw_path": FILE.encode(),
            "query_string": f"examination_code={code}&format=edf".encode(),
            "headers": [(b"authorization", ("Bearer " + item["token"]).encode())],
            "server": ("127.0.0.1", 8765),
            "client": ("127.0.0.1", 1234),
        }
        await asyncio.wait_for(service.app(scope, receive, send), timeout=1)

    asyncio.run(invoke())
    assert cancelled == [True]
    assert service.downloads.acquire(False)
    assert service.downloads.acquire(False)
    service.downloads.release()
    service.downloads.release()


def test_completed_downloads_do_not_fill_temporary_job_quota(api, legacy_record):
    import time

    client, app, _, _ = api
    item = credential(client)
    enable_database(app.state.integration)
    app.state.exports.limits.max_jobs = 1
    with Session(app.state.engine) as db:
        code = db.scalar(select(Examination.eeg_number))
    with TestClient(app.state.integration.app) as external:
        for _ in range(2):
            deadline = time.monotonic() + 3
            while True:
                response = external.get(
                    FILE,
                    params={"examination_code": code, "format": "edf"},
                    headers={"Authorization": "Bearer " + item["token"]},
                )
                if response.status_code != 409 or time.monotonic() > deadline:
                    break
                time.sleep(0.05)
            assert response.status_code == 200, response.text


@pytest.mark.parametrize("change", ["deactivate", "rotate", "disable", "acquisition", "deleted"])
def test_stream_rechecks_state_after_first_chunk(api, legacy_record, change):
    import asyncio

    from starlette.requests import Request

    from eeg_backend.infrastructure.persistence.models import (
        AcquisitionSession,
        IntegrationConfiguration,
    )

    client, app, _, _ = api
    item = credential(client)
    service = app.state.integration
    enable_database(service)
    with Session(app.state.engine) as db:
        record = db.scalar(select(Examination))
        code, rid, sid = record.eeg_number, record.id, record.acquisition_session_id
    principal = service.authenticate(item["token"])
    endpoint = next(route.endpoint for route in service.app.routes if route.path == FILE)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def consume():
        request = Request({"type": "http", "headers": []}, receive)
        request.state.token = item["token"]
        response = await endpoint(request, principal, code, "edf")
        job = next(iter(app.state.exports.jobs.values()))
        job.file.path.write_bytes(b"x" * (3 * 256 * 1024))
        assert len(await anext(response.body_iterator)) == 256 * 1024
        if change == "deactivate":
            client.put(
                f"/api/admin/integration/clients/{item['id']}/active", json={"active": False}
            )
        elif change == "rotate":
            client.post(f"/api/admin/integration/clients/{item['id']}/rotate")
        else:
            with Session(app.state.engine) as db:
                if change == "disable":
                    db.get(IntegrationConfiguration, 1).enabled = False
                elif change == "acquisition":
                    db.get(AcquisitionSession, sid).state = "ready"
                else:
                    db.get(Examination, rid).deleted_at = 1
                db.commit()
        with pytest.raises(StopAsyncIteration):
            await anext(response.body_iterator)
        assert job.leases == 0

    asyncio.run(consume())
    assert service.downloads.acquire(False)
    assert service.downloads.acquire(False)
    service.downloads.release()
    service.downloads.release()
