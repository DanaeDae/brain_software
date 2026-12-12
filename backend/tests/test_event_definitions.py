import sqlite3
from uuid import uuid4

import test_playback
from sqlalchemy import event

setup = test_playback.setup
url = test_playback.url


def test_batch_snapshots_and_conflict(setup):
    _, client, _ = setup
    path = "/api/settings/events"
    rows = client.get(path)
    assert rows.status_code == 200
    assert len(rows.json()) == 22
    a, b = rows.json()[:2]
    swapped = [
        dict(
            event_uid=x["event_uid"],
            version=x["version"],
            name=y["name"],
            code=y["code"],
            color=y["color"],
        )
        for x, y in [(a, b), (b, a)]
    ]
    result = client.post(path + "/batch", json={"updated": swapped})
    assert result.status_code == 200, result.text
    assert client.post(path + "/batch", json={"updated": swapped}).status_code == 409
    uid = str(uuid4())
    values = dict(event_uid=uid, name="测试", code="EYE-100", color="#abcdef")
    assert client.post(path + "/batch", json={"created": [values]}).status_code == 200
    row = next(x for x in client.get(path).json() if x["event_uid"] == uid)
    assert row["color"] == "#ABCDEF" and row["created_by"] is not None
    assert (
        client.post(
            path + "/batch", json={"created": [dict(values, event_uid=str(uuid4()), created_by=1)]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            path + "/batch", json={"created": [dict(values, event_uid=str(uuid4()), code="123")]}
        ).status_code
        == 422
    )


def test_final_state_uniqueness_rolls_back_and_delete_reuse(setup):
    _, c, _ = setup
    path = "/api/settings/events"
    before = c.get(path).json()
    a, b = before[:2]
    conflict = dict(
        event_uid=a["event_uid"],
        version=a["version"],
        name=b["name"],
        code=a["code"],
        color=a["color"],
    )
    assert c.post(path + "/batch", json={"updated": [conflict]}).status_code == 409
    color_conflict = dict(conflict, name=a["name"], color=b["color"].lower())
    assert c.post(path + "/batch", json={"updated": [color_conflict]}).status_code == 409
    assert c.get(path).json() == before
    new = dict(event_uid=str(uuid4()), name=a["name"], code=a["code"], color=a["color"])
    assert (
        c.post(
            path + "/batch",
            json={
                "deleted": [{"event_uid": a["event_uid"], "version": a["version"]}],
                "created": [new],
            },
        ).status_code
        == 200
    )
    assert any(x["event_uid"] == new["event_uid"] for x in c.get(path).json())


def test_database_write_lock_reports_busy_and_preserves_events(setup):
    settings, client, _ = setup
    path = "/api/settings/events"
    before = client.get(path).json()
    created = {
        "event_uid": str(uuid4()), "name": "锁释放后新增", "code": "AFTER_LOCK", "color": "#ABCDEF",
    }

    @event.listens_for(client.app.state.engine, "checkout")
    def fail_on_busy(connection, _record, _proxy):
        connection.execute("PRAGMA busy_timeout=0")

    with sqlite3.connect(settings.database_path) as lock:
        lock.execute("BEGIN IMMEDIATE")
        response = client.post(path + "/batch", json={"created": [created]})

    assert response.status_code == 503, response.text
    assert response.json()["code"] == "database_busy"
    assert client.get(path).json() == before
    assert client.post(path + "/batch", json={"created": [created]}).status_code == 200


def test_shared_event_library_and_server_actor(setup):
    from eeg_backend.application.auth import create_user

    settings, c, _ = setup
    path = "/api/settings/events"
    event = c.get(path).json()[0]
    create_user(settings, "second", "Other123456")
    c.post("/api/auth/logout")
    c.post("/api/auth/login", json={"username": "second", "password": "Other123456"})
    changed = dict(
        event_uid=event["event_uid"],
        version=event["version"],
        name="其他账号改名",
        code=event["code"],
        color="#abcdef",
    )
    result = c.post(path + "/batch", json={"updated": [changed]})
    assert result.status_code == 200
    row = next(x for x in result.json() if x["event_uid"] == event["event_uid"])
    assert row["updated_by"] is not None and row["created_by"] is None
    c.post("/api/auth/logout")
    assert c.get(path).status_code == 401


def test_new_events_keep_creation_order_within_the_same_second(setup, monkeypatch):
    _, client, _ = setup
    monkeypatch.setattr("eeg_backend.application.events.time", lambda: 1_800_000_000)
    path = "/api/settings/events"
    presets = client.get(path).json()
    created = [
        dict(
            event_uid=f"00000000-0000-4000-8000-{index:012d}",
            name=f"自定义事件 {index}", code=f"CUSTOM_{index}", color=f"#ABC{index:03d}",
        )
        for index in (3, 2, 1)
    ]
    for batch in (created[:2], created[2:]):
        saved = client.post(path + "/batch", json={"created": batch})
        assert saved.status_code == 200, saved.text
    items = client.get(path).json()
    assert items[:len(presets)] == presets
    assert [item["event_uid"] for item in items[len(presets):]] == [
        item["event_uid"] for item in created
    ]
