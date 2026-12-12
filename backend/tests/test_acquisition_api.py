import asyncio
import json
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pyedflib
import pytest
from capture_fixture import CaptureFixtureAdapter, install_capture_fixture
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.websockets import WebSocket, WebSocketDisconnect
from test_acquisition_sessions import setup  # noqa: F401

from eeg_backend.application.auth import create_user
from eeg_backend.domain.acquisition import PreviewFilterSettings
from eeg_backend.domain.exports import ExportLimits, ExportSource
from eeg_backend.exports.writer import convert_record
from eeg_backend.infrastructure.devices.ab32_capture import AB32CaptureError
from eeg_backend.infrastructure.persistence.models import LoginSession, User
from eeg_backend.main import create_app

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


@pytest.fixture
def client(setup):  # noqa: F811 - shared fixture imported intentionally
    _, request, engine, settings = setup
    with TestClient(create_app(settings), headers=HEADERS) as client:
        install_capture_fixture(client.app.state.acquisition)
        client.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        yield client, request, engine, settings


def prepare(client, request):
    response = client.post("/api/acquisition/sessions", json=request.model_dump())
    assert response.status_code == 201, response.text
    session_id = response.json()["id"]
    client.app.state.acquisition._wait(1, session_id, {"ready"})
    return session_id


def stop(client, session_id, state="completed"):
    response = client.post(f"/api/acquisition/sessions/{session_id}/stop")
    assert response.status_code == 200, response.text
    assert response.json()["state"] in {"stopping", state}
    return client.app.state.acquisition._wait(1, session_id, {state})


def test_simulated_acquisition_source_is_rejected(client):
    c, request, _, _ = client
    response = c.post("/api/acquisition/sessions", json={
        **request.model_dump(), "source_type": "synthetic",
    })
    assert response.status_code == 422
    assert [error["loc"] for error in response.json()["detail"]] == [["body", "source_type"]]
    assert c.get("/api/acquisition/sessions/active").json() is None


@pytest.mark.parametrize("filtered", [False, True])
def test_pause_resume_saves_same_record_with_pause_boundary(client, filtered):
    c, request, _, settings = client
    if filtered:
        request = request.model_copy(update={
            "preview_filters": PreviewFilterSettings(notch="power50"),
        })
    sid = prepare(c, request)
    url = f"/api/acquisition/sessions/{sid}"
    started = c.post(f"{url}/start").json()
    time.sleep(0.25)
    paused = c.post(f"{url}/pause")
    assert paused.status_code == 200, paused.text
    assert paused.json()["state"] == "paused"
    assert paused.json()["paused_at"] is not None
    assert c.get("/api/acquisition/sessions/active").json()["id"] == sid
    assert c.post(f"{url}/markers", json={"value": 1}).status_code == 409
    assert c.post(f"{url}/pause").json()["pause_revision"] == paused.json()["pause_revision"]
    time.sleep(0.25)
    resumed = c.post(f"{url}/resume").json()
    assert resumed["state"] == "recording"
    assert resumed["paused_at"] is None
    assert resumed["paused_seconds"] >= 0.25
    assert resumed["examination_code"] == started["examination_code"]
    preview_pause = None
    with c.websocket_connect(f"{url}/stream", headers=HEADERS) as stream:
        for _ in range(12):
            message = stream.receive()
            if "text" in message:
                payload = json.loads(message["text"])
                if payload["type"] == "preview_pauses":
                    preview_pause = payload["payload"][0]
                    break
    assert preview_pause is not None
    time.sleep(0.25)
    assert c.post(f"{url}/pause").json()["state"] == "paused"
    completed = stop(c, sid)
    records = c.get(f"/api/patients/{request.patient_id}/records").json()
    assert len(records) == 1
    record_id = records[0]["id"]
    playback = f"/api/patients/{request.patient_id}/records/{record_id}/playback"
    samples = c.get(f"{playback}/samples", params={"start_sample": 0, "count": 500}).json()
    pauses = samples["pauses"]
    assert len(pauses) == 2
    assert 0 < pauses[0]["sample_index"] < completed.sample_count
    assert preview_pause == pauses[0]["sample_index"]
    assert pauses[0]["duration_seconds"] >= 0.25
    assert pauses[1]["sample_index"] == completed.sample_count
    assert samples["break_samples"] == [pauses[0]["sample_index"]]
    end = pauses[0]["sample_index"] + 1
    after_pause = c.get(f"{playback}/samples", params={"start_sample": end, "count": 1}).json()
    assert after_pause["paused_seconds_before"] == pauses[0]["duration_seconds"]
    fft = c.get(f"{playback}/fft", params={"end_sample": end, "source": "raw"}).json()
    assert fft["continuity_start"] == pauses[0]["sample_index"]
    assert fft["amplitudes"] is None

    source = ExportSource(
        record_id=record_id, patient_id=request.patient_id, session_id=sid, source_type="ab32_test",
        recording_dir=settings.data_dir / "records" / sid,
    )
    exported = convert_record(
        source, "edf", settings.data_dir / "pause.edf", limits=ExportLimits(),
        report=lambda *args: None, cancelled=lambda: False,
    )
    with pyedflib.EdfReader(str(exported.path)) as reader:
        _, _, annotations = reader.readAnnotations()
        assert f"ACQUISITION_PAUSE={pauses[0]['duration_seconds']:.3f}s" in annotations


class ChannelInputRetryAdapter(CaptureFixtureAdapter):
    failed_once = False

    def set_input_types(self, changes):
        super().set_input_types(changes)
        if not self.failed_once:
            self.failed_once = True
            raise AB32CaptureError("connection_failed", "lost acknowledgement")
        assert len(changes) == self.channel_count


def sign_in_as_builtin_admin(c, engine):
    with Session(engine) as db:
        account = db.get(User, 1)
        account.username = "admin"
        account.role = "admin"
        db.commit()
    assert c.post(
        "/api/auth/login", json={"username": "admin", "password": "Demo123456"},
    ).status_code == 200


def test_channel_inputs_require_debug_and_pause_and_retry_unconfirmed_writes(client):
    c, request, engine, _ = client
    sign_in_as_builtin_admin(c, engine)
    install_capture_fixture(c.app.state.acquisition, adapter=ChannelInputRetryAdapter)
    sid = prepare(c, request)
    url = f"/api/acquisition/sessions/{sid}"
    settings = f"{url}/channel-inputs"
    normal = ["normal"] * request.channel_count
    desired = {"input_types": ["test", *normal[1:]]}
    assert c.put(settings, json=desired).status_code == 403
    assert c.put("/api/auth/debug-mode", json={"enabled": True}).status_code == 200
    assert c.get(settings).status_code == 409
    assert c.post(f"{url}/start").status_code == 200
    assert c.put(settings, json=desired).status_code == 409
    time.sleep(0.15)
    assert c.post(f"{url}/pause").json()["state"] == "paused"
    assert c.get(settings).json() == {"input_types": normal, "confirmed": True}
    assert c.put(settings, json={"input_types": ["test"]}).status_code == 422
    assert c.put(settings, json={"input_types": ["raw", *normal[1:]]}).status_code == 422
    failed = c.put(settings, json=desired)
    assert failed.status_code == 409 and failed.json()["code"] == "configuration_unconfirmed"
    assert c.get(settings).json() == {"input_types": normal, "confirmed": False}
    assert c.post(f"{url}/resume").status_code == 409
    assert c.put(settings, json=desired).json() == {**desired, "confirmed": True}
    assert c.get(settings).json() == {**desired, "confirmed": True}
    assert c.put("/api/auth/debug-mode", json={"enabled": False}).status_code == 200
    assert c.post(f"{url}/resume").status_code == 403
    assert c.put("/api/auth/debug-mode", json={"enabled": True}).status_code == 200
    assert c.post(f"{url}/resume").json()["state"] == "recording"
    stop(c, sid)


def test_channel_inputs_reject_a_doctor_with_legacy_debug_state(client):
    c, request, engine, _ = client
    sid = prepare(c, request)
    with Session(engine) as db:
        db.scalars(select(LoginSession)).one().advanced_access = True
        db.commit()
    url = f"/api/acquisition/sessions/{sid}/channel-inputs"
    assert c.get(url).status_code == 403
    assert c.put(url, json={"input_types": ["normal"] * request.channel_count}).status_code == 403


class ResumeFailureAdapter(CaptureFixtureAdapter):
    def resume(self):
        raise AB32CaptureError("connection_failed", "采集盒未确认续采")


class PauseFailureAdapter(CaptureFixtureAdapter):
    def stop(self):
        raise AB32CaptureError(
            "connection_failed", "采集盒通信中断或超时", endpoint="GET /description.xml",
        )

    def release(self):
        CaptureFixtureAdapter.stop(self)
        raise AB32CaptureError("cleanup_failed", "未能确认采集盒已退出测试状态")


def test_pause_transport_failure_preserves_record_without_inventing_a_pause(client):
    c, request, _, _ = client
    manager = c.app.state.acquisition
    install_capture_fixture(manager, adapter=PauseFailureAdapter)
    sid = prepare(c, request)
    url = f"/api/acquisition/sessions/{sid}"
    started = c.post(f"{url}/start").json()
    time.sleep(0.25)
    pause = c.post(f"{url}/pause")
    assert pause.status_code == 409
    assert pause.json()["code"] == "pause_failed"
    completed = c.get(url).json()
    assert completed["state"] == "completed"
    assert completed["sample_count"] > 0
    assert completed["paused_at"] is None and completed["paused_seconds"] == 0
    assert "已保存" in completed["error"]["message"]
    assert completed["error"]["cleanup_warning"]
    records = c.get(f"/api/patients/{request.patient_id}/records").json()
    assert [record["eeg_number"] for record in records] == [started["examination_code"]]
    playback = f"/api/patients/{request.patient_id}/records/{records[0]['id']}/playback"
    response = c.get(f"{playback}/samples", params={"start_sample": 0, "count": 500})
    assert response.status_code == 200
    assert not response.json().get("pauses")


def test_resume_failure_preserves_pre_pause_samples_as_a_completed_record(client):
    c, request, _, _ = client
    manager = c.app.state.acquisition
    install_capture_fixture(manager, adapter=ResumeFailureAdapter)
    sid = prepare(c, request)
    url = f"/api/acquisition/sessions/{sid}"
    start = c.post(f"{url}/start").json()
    time.sleep(0.25)
    assert c.post(f"{url}/pause").json()["state"] == "paused"
    resume = c.post(f"{url}/resume")
    assert resume.status_code == 409
    assert resume.json()["code"] == "resume_failed"
    completed = manager._wait(1, sid, {"completed"})
    assert completed.sample_count > 0
    assert completed.error["code"] == "resume_failed"
    records = c.get(f"/api/patients/{request.patient_id}/records").json()
    assert [record["eeg_number"] for record in records] == [start["examination_code"]]


def test_resume_requires_the_original_verified_pairing(client):
    c, request, _, _ = client
    sid = prepare(c, request)
    url = f"/api/acquisition/sessions/{sid}"
    assert c.post(f"{url}/start").status_code == 200
    time.sleep(0.25)
    assert c.post(f"{url}/pause").json()["state"] == "paused"
    assert c.delete("/api/settings/acquisition-box/pairing").status_code == 200
    assert c.post(f"{url}/resume").json()["code"] == "not_paired"
    assert c.get(url).json()["state"] == "paused"
    assert stop(c, sid).sample_count > 0


class NoSamplesUntilResumeAdapter(CaptureFixtureAdapter):
    resumed = False

    def _elapsed_samples(self):
        return super()._elapsed_samples() if self.resumed else 0

    def resume(self):
        super().resume()
        self.markers.clear()
        self.resumed = True


def test_pause_retires_live_marker_with_no_pre_pause_sample(client):
    c, request, _, _ = client
    manager = c.app.state.acquisition
    install_capture_fixture(manager, adapter=NoSamplesUntilResumeAdapter)
    sid = prepare(c, request)
    url = f"/api/acquisition/sessions/{sid}"
    event = {
        "event_uid": str(uuid4()), "name": "暂停前标记", "code": "PAUSE_MARK", "color": "#226699",
    }
    assert c.post("/api/settings/events/batch", json={"created": [event]}).status_code == 200
    assert c.post(f"{url}/start").status_code == 200
    marker = {"marker_uid": str(uuid4()), "event_uid": event["event_uid"], "event_version": 1}
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(c.post, f"{url}/markers", json=marker)
        deadline = time.monotonic() + 2
        while not manager.pending_live_markers.get(sid) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert manager.pending_live_markers.get(sid) == 1
        assert c.post(f"{url}/pause").json()["state"] == "paused"
        assert result.result(timeout=2).json()["code"] == "marker_unlocated"
    assert manager.pending_live_markers[sid] == 0
    assert c.post(f"{url}/resume").json()["state"] == "recording"
    marker["marker_uid"] = str(uuid4())
    assert c.post(f"{url}/markers", json=marker).status_code == 201
    stop(c, sid)


def test_fixed_product_rejects_unsupported_channel_and_cutoffs(setup, monkeypatch):  # noqa: F811
    _, request, engine, settings = setup
    monkeypatch.setenv("EEG_PRODUCT_SPEC", "NS-M0801")
    with TestClient(create_app(settings), headers=HEADERS) as client:
        install_capture_fixture(client.app.state.acquisition)
        client.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        payload = request.model_dump()
        response = client.post("/api/acquisition/sessions", json={**payload, "channel_count": 32})
        assert response.status_code == 422
        assert response.json()["code"] == "product_channel_count"
        response = client.post("/api/acquisition/sessions", json={
            **payload, "channel_count": 8,
            "preview_filters": {"notch": "off", "low_hz": 0.53, "high_hz": 100},
        })
        assert response.status_code == 422
        assert response.json()["code"] == "product_bandpass_range"
        sign_in_as_builtin_admin(client, engine)
        assert client.put("/api/auth/debug-mode", json={"enabled": True}).status_code == 200
        for cutoff in ({"low_hz": 0.16}, {"high_hz": 100}):
            response = client.post("/api/acquisition/sessions", json={
                **payload, "channel_count": 8, "preview_filters": {"notch": "off", **cutoff},
            })
            assert response.status_code == 422
            assert response.json()["code"] == "product_bandpass_range"
        response = client.post("/api/acquisition/sessions", json={
            **payload, "channel_count": 8,
            "preview_filters": {"notch": "off", "low_hz": 0.53, "high_hz": 70},
        })
        assert response.status_code == 201


def test_anonymous_and_foreign_user_denied(client):
    c, request, _, settings = client
    sid = prepare(c, request)
    c.cookies.clear()
    assert c.get(f"/api/acquisition/sessions/{sid}").status_code == 401
    create_user(settings, "other", "Demo123456")
    c.post("/api/auth/login", json={"username": "other", "password": "Demo123456"})
    assert c.post(f"/api/acquisition/sessions/{sid}/stop").status_code == 403


def test_websocket_rejects_foreign_origin(client):
    c, request, _, _ = client
    sid = prepare(c, request)
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect(
            f"/api/acquisition/sessions/{sid}/stream",
            headers={"Origin": "https://untrusted.invalid"},
        ):
            pass


def preview_burst_worker(config, commands, events, previews, release_burst):
    descriptor = CaptureFixtureAdapter(config.session_id).prepare(config.adapter_config)
    events.send({"type": "ready", "descriptor": descriptor.model_dump()})
    if commands.recv()["type"] == "start":
        events.send({"type": "recording"})
        for sequence in range(3):
            if sequence == 1 and not release_burst.wait(5):
                break
            previews.put({
                "batch_sequence": sequence,
                "batch": {
                    "session_id": config.session_id, "batch_sequence": sequence,
                    "first_sample_index": sequence * 25, "sample_count": 25,
                },
                "preview_skipped_batches": 0,
            })
        commands.recv()
    events.send({"type": "cancelled"})


def test_websocket_keeps_both_preview_batches_arriving_between_sends(client, monkeypatch):
    c, request, _, _ = client
    manager = c.app.state.acquisition
    release_burst = manager.ctx.Event()
    manager.worker_factory = lambda *, target, args: manager.ctx.Process(
        target=preview_burst_worker,
        args=(*args, release_burst),
    )
    send_json = WebSocket.send_json

    async def delayed_first_preview(ws, message):
        await send_json(ws, message)
        if message["type"] == "preview" and message["payload"]["batch_sequence"] == 0:
            release_burst.set()
            await asyncio.sleep(0.25)

    monkeypatch.setattr(WebSocket, "send_json", delayed_first_preview)
    sid = prepare(c, request)
    path = f"/api/acquisition/sessions/{sid}"
    assert c.post(path + "/start").status_code == 200
    try:
        with c.websocket_connect(path + "/stream") as ws:
            received = []
            while len(received) < 3:
                message = ws.receive_json()
                if message["type"] == "preview":
                    sequence = message["payload"]["batch_sequence"]
                    assert sequence == len(received), "Preview skipped a batch with contiguous data"
                    received.append(message["payload"]["first_sample_index"])
            assert received == [0, 25, 50]
    finally:
        stop(c, sid, "cancelled")


def test_start_retry_after_lost_response_uses_same_worker(client):
    c, request, _, _ = client
    sid = prepare(c, request)
    path = f"/api/acquisition/sessions/{sid}"
    started = c.post(path + "/start")
    assert started.status_code == 200
    retry = c.post(path + "/start").json()
    assert retry["id"] == sid
    assert retry["examination_code"] == started.json()["examination_code"]
    assert retry["examination_code"].startswith("EX-")
    time.sleep(0.15)
    stop(c, sid)


def test_logout_conflicts_while_active(client):
    c, request, _, _ = client
    sid = prepare(c, request)
    assert c.post("/api/auth/logout").status_code == 409
    stop(c, sid, "cancelled")
    assert c.post("/api/auth/logout").status_code == 204


def test_expired_cookie_disconnects_preview_without_stopping_recording(client):
    c, request, engine, _ = client
    sid = prepare(c, request)
    c.post(f"/api/acquisition/sessions/{sid}/start")
    with c.websocket_connect(f"/api/acquisition/sessions/{sid}/stream", headers=HEADERS) as ws:
        assert ws.receive_json()["type"] == "descriptor"
        with Session(engine) as db:
            for row in db.query(LoginSession):
                row.expires_at = 0
            db.commit()
        with pytest.raises(WebSocketDisconnect):
            for _ in range(100):
                ws.receive_json()
    assert c.app.state.acquisition.get(1, sid).state == "recording"


def test_reauthentication_recovers_owned_session(client):
    c, request, _, _ = client
    sid = prepare(c, request)
    c.cookies.clear()
    c.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
    assert c.get("/api/acquisition/sessions/active").json()["id"] == sid


def test_exit_status_is_anonymous_and_contains_no_patient_data(client):
    c, request, _, _ = client
    prepare(c, request)
    c.cookies.clear()
    result = c.get("/api/acquisition/sessions/exit-status")
    assert result.status_code == 200
    assert result.json() == {"active": True}


def test_marker_request_time_is_preserved(client):
    c, request, _, settings = client
    sid = prepare(c, request)
    path = f"/api/acquisition/sessions/{sid}"
    c.post(path + "/start")
    before = time.time()
    assert c.post(path + "/markers", json={"value": 7}).status_code == 204
    time.sleep(0.2)
    stop(c, sid)
    events = [
        json.loads(line)
        for line in (settings.data_dir / "records" / sid / "events.jsonl").read_text().splitlines()
    ]
    marker = next(e for e in events if e["type"] == "marker")
    assert marker["sample_index"] >= 0
    assert before <= marker["requested_at"] <= time.time()


def test_named_live_marker_is_confirmed_snapshotted_and_editable(client):
    c, request, _, settings = client
    sid = prepare(c, request)
    path = f"/api/acquisition/sessions/{sid}"
    events_path = "/api/settings/events/batch"
    event_uid, marker_uid = str(uuid4()), str(uuid4())
    event = {
        "event_uid": event_uid, "name": "实时测试事件", "code": "LIVE_TEST", "color": "#226699",
    }
    assert c.post(events_path, json={"created": [event]}).status_code == 200
    payload = {"marker_uid": marker_uid, "event_uid": event_uid, "event_version": 1}
    assert c.post(path + "/markers", json=payload).status_code == 409
    started = c.post(path + "/start")
    assert started.status_code == 200
    assert c.post(path + "/markers", json={**payload, "event_version": 2}).status_code == 409

    created = c.post(path + "/markers", json=payload)
    assert created.status_code == 201, created.text
    marker = created.json()
    assert marker["event"]["marker_uid"] == marker_uid
    assert marker["event"]["name"] == event["name"]
    assert marker["sample_index"] >= 0
    assert c.post(path + "/markers", json=payload).json() == marker
    renamed = c.post(events_path, json={"updated": [{**event, "name": "改名后", "version": 1}]})
    assert renamed.status_code == 200
    stop(c, sid)

    records = c.get(f"/api/patients/{request.patient_id}/records").json()
    code = started.json()["examination_code"]
    record = next(item for item in records if item["eeg_number"] == code)
    assert record["filename"] == f"{code}.eegrecord.zip"
    base = f"/api/patients/{request.patient_id}/records/{record['id']}/markers"
    query = {"start_sample": 0, "end_sample": c.get(path).json()["sample_count"]}
    rows = c.get(base, params=query).json()["items"]
    assert len(rows) == 1
    row = rows[0]
    assert row["marker_uid"] == marker_uid
    assert row["sample_index"] == marker["sample_index"]
    assert row["event_name_snapshot"] == event["name"]
    assert row["event_color_snapshot"] == event["color"]

    target = 0 if row["sample_index"] else 1
    moved = c.patch(f"{base}/{marker_uid}", json={"sample_index": target, "version": 1})
    assert moved.status_code == 200
    assert moved.json()["sample_index"] == target
    assert c.request("DELETE", f"{base}/{marker_uid}", json={"version": 2}).status_code == 204
    assert c.get(base, params=query).json()["items"] == []
    raw = (settings.data_dir / "records" / sid / "events.jsonl").read_text().splitlines()
    [original] = [value for line in raw if (value := json.loads(line)).get("event")]
    assert original["sample_index"] == marker["sample_index"]
    assert original["event"]["name"] == event["name"]


@pytest.mark.parametrize("state", ["preparing", "ready", "recording", "stopping"])
def test_each_active_stage_preserves_login_on_logout(client, state):
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession

    c, request, engine, _ = client
    sid = prepare(c, request)
    with Session(engine) as db:
        db.get(AcquisitionSession, sid).state = state
        db.commit()
    assert c.post("/api/auth/logout").status_code == 409
    assert c.get("/api/auth/me").status_code == 200
    assert c.get("/api/acquisition/sessions/exit-status").json() == {"active": True}
    assert c.app.state.acquisition.get(1, sid).state == state
    # No worker was started: restore ready so fixture cleanup can cancel immediately.
    with Session(engine) as db:
        db.get(AcquisitionSession, sid).state = "ready"
        db.commit()


def test_logout_and_prepare_cannot_cross_the_session_revocation(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from eeg_backend.api import auth

    c, request, _, _ = client
    revoking, resume, preparing = Event(), Event(), Event()
    original = auth.revoke_session

    def delayed_revoke(*args):
        revoking.set()
        assert resume.wait(5)
        return original(*args)

    def concurrent_prepare():
        preparing.set()
        return c.post("/api/acquisition/sessions", json=request.model_dump())

    monkeypatch.setattr(auth, "revoke_session", delayed_revoke)
    with ThreadPoolExecutor(2) as pool:
        logout = pool.submit(c.post, "/api/auth/logout")
        assert revoking.wait(5)
        acquisition = pool.submit(concurrent_prepare)
        try:
            assert preparing.wait(5)
            # The existing prepare route rechecks the session inside the same lock.
            from concurrent.futures import wait
            assert not wait([acquisition], timeout=0.3).done
        finally:
            resume.set()
        assert logout.result().status_code == 204
        assert acquisition.result().status_code == 401
    assert c.app.state.acquisition.active(1) is None


@pytest.mark.parametrize("channel_count", [8, 16, 32])
def test_ab32_session_uses_selected_patient_and_persists_duration(client, channel_count):
    from eeg_backend.infrastructure.persistence.models import Examination

    c, request, engine, _ = client
    path = "/api/acquisition/sessions"
    values = request.model_dump() | {"channel_count": channel_count, "duration_minutes": 1}
    for invalid in (0, 100, 1.5, "1"):
        assert c.post(path, json={**values, "duration_minutes": invalid}).status_code == 422
    assert c.post(path, json={**values, "channel_count": 12}).status_code == 422
    prepared = c.post(path, json=values)
    assert prepared.status_code == 201, prepared.text
    session_id = prepared.json()["id"]
    session = c.app.state.acquisition._wait(1, session_id, {"ready"})
    assert session.snapshot["duration_minutes"] == 1
    assert len(session.descriptor.channels) == channel_count
    assert c.post(path, json=values).json()["id"] == session_id
    assert c.post(path, json={**values, "duration_minutes": 2}).status_code == 409
    different_count = 8 if channel_count != 8 else 16
    assert c.post(path, json={**values, "channel_count": different_count}).status_code == 409

    session_path = f"{path}/{session_id}"
    assert c.post(f"{session_path}/start").json()["state"] == "recording"
    with c.websocket_connect(f"{session_path}/stream", headers=HEADERS) as ws:
        while True:
            message = ws.receive_json()
            if message["type"] == "preview":
                assert len(message["payload"]["eeg"]) == channel_count
                break
    stop(c, session_id)
    with Session(engine) as db:
        record = db.query(Examination).filter_by(acquisition_session_id=session_id).one()
        assert record.patient_id == request.patient_id
        assert record.source_type == "ab32_test"
        assert record.sample_rate == 250
        assert record.channel_count == channel_count


def test_acquisition_freezes_preview_filters(client):
    c, request, engine, _ = client
    path = "/api/acquisition/sessions"
    filters = {"notch": "narrow50", "low_hz": 0.5, "high_hz": 70, "bandpass_order": 3}
    values = request.model_dump()
    for invalid in (
        filters | {"notch": "adaptive"}, filters | {"high_hz": 125},
        filters | {"low_hz": 70},
        {"notch": "off", "bandpass_order": 1},
        *(filters | {"bandpass_order": order} for order in (0, 5, True, 1.5, "2")),
    ):
        assert c.post(path, json={**values, "preview_filters": invalid}).status_code == 422
    assert c.post(path, json={**values, "preview_filters": filters}).status_code == 403
    sign_in_as_builtin_admin(c, engine)
    assert c.put("/api/auth/debug-mode", json={"enabled": True}).status_code == 200
    response = c.post(path, json={**values, "preview_filters": filters})
    assert response.status_code == 201, response.text
    session = response.json()
    assert session["snapshot"]["preview_filters"] == filters
    assert c.get(f"{path}/active").json()["snapshot"]["preview_filters"] == filters
    assert c.post(path, json={**values, "preview_filters": filters}).json()["id"] == session["id"]
    assert c.post(
        path, json={**values, "preview_filters": filters | {"bandpass_order": 2}},
    ).status_code == 409
    updated = c.post(path, json={**values, "preview_filters": filters | {"notch": "off"}})
    assert updated.status_code == 409
    assert c.post(path, json=values).status_code == 409


@pytest.mark.parametrize("cutoff", [{"low_hz": 0.5}, {"high_hz": 70}])
def test_single_cutoff_requires_debug_and_is_frozen_in_the_snapshot(client, cutoff):
    c, request, engine, _ = client
    path = "/api/acquisition/sessions"
    filters = {"notch": "off", "bandpass_order": 4, **cutoff}
    values = request.model_dump() | {"preview_filters": filters}
    assert c.post(path, json=values).status_code == 403
    sign_in_as_builtin_admin(c, engine)
    assert c.post(path, json=values).status_code == 403
    assert c.put("/api/auth/debug-mode", json={"enabled": True}).status_code == 200
    response = c.post(path, json=values)
    assert response.status_code == 201, response.text
    assert response.json()["snapshot"]["preview_filters"] == filters


def test_websocket_sends_latest_filtered_window(client):
    c, request, _, _ = client
    data = request.model_dump() | {"preview_filters": {"notch": "power50"}}
    created = c.post("/api/acquisition/sessions", json=data)
    assert created.status_code == 201
    session_id = created.json()["id"]
    path = f"/api/acquisition/sessions/{session_id}"
    c.app.state.acquisition._wait(1, session_id, {"ready"})
    assert c.post(path + "/start").status_code == 200
    with c.websocket_connect(path + "/stream", headers=HEADERS) as ws:
        windows = []
        for _ in range(8):
            message = ws.receive()
            if "bytes" in message:
                payload = message["bytes"]
                start, count, channels = struct.unpack_from("<QII", payload)
                assert start == 0 and channels == 16 and len(payload) == 16 + count * channels * 4
                windows.append(count)
                if len(windows) == 2:
                    break
        assert len(windows) == 2 and windows[1] > windows[0] > 0
    stop(c, session_id)


def test_fft_subscription_uses_saved_filters_only_for_filtered_spectrum(client, monkeypatch):
    from collections import deque

    c, request, _, _ = client
    manager = c.app.state.acquisition

    sid = prepare(c, request.model_copy(update={
        "preview_filters": PreviewFilterSettings(notch="narrow50"),
    }))
    path = f"/api/acquisition/sessions/{sid}"

    # The real worker produces a 9 Hz + 50 Hz signal. Observe which stream
    # messages carry spectra while a second connection joins and leaves.
    original = manager.previews_after
    fft_frames = deque(maxlen=2)

    def observe(session_id, last_sequence):
        frames = original(session_id, last_sequence)
        fft_frames.extend(frame["fft"] for frame in frames if "fft" in frame)
        return frames

    monkeypatch.setattr(manager, "previews_after", observe)
    assert c.post(path + "/start").status_code == 200
    try:
        with c.websocket_connect(path + "/stream") as ws:
            while not isinstance(ws.receive().get("bytes"), bytes):
                pass
            assert not fft_frames
            ws.send_json({"type": "fft", "enabled": True})

            def receive_spectrum():
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    message = ws.receive()
                    if "text" in message:
                        frame = json.loads(message["text"])
                        if frame["type"] == "fft" and frame["payload"]["raw"] is not None:
                            return frame["payload"]
                pytest.fail("FFT frames were not sent")

            first = receive_spectrum()
            rate = c.get(path).json()["descriptor"]["sample_rate_hz"]
            at_50_hz = round(50 * first["window_size"] / rate)
            assert first["raw"][0][at_50_hz] > 8
            assert first["filtered"][0][at_50_hz] < first["raw"][0][at_50_hz] / 3
            with c.websocket_connect(path + "/stream") as other:
                other.receive_json()
                other.send_json({"type": "fft", "enabled": True})
            assert receive_spectrum()["end_sample"] > first["end_sample"]
    finally:
        stop(c, sid)
