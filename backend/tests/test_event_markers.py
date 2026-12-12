from uuid import uuid4

import pytest
import test_playback
from playback_fixture import CONFIGURATIONS

from eeg_backend.application.auth import create_user

setup = test_playback.setup
url = test_playback.url


def test_marker_snapshot_version_and_idempotence(setup):
    settings, c, records = setup
    event = c.get("/api/settings/events").json()[0]
    path = url(records[0]).removesuffix("/playback") + "/markers"
    payload = dict(
        marker_uid=str(uuid4()),
        event_uid=event["event_uid"],
        event_version=event["version"],
        sample_index=3084,
    )
    r = c.post(path, json=payload)
    assert r.status_code == 201, r.text
    marker = r.json()
    uid = marker["marker_uid"]
    assert marker["event_name_snapshot"] == event["name"]
    create_user(settings, "second", "Other123456")
    c.post("/api/auth/logout")
    c.post("/api/auth/login", json={"username": "second", "password": "Other123456"})
    moved = c.patch(path + "/" + uid, json={"version": 1, "sample_index": 3250})
    assert moved.status_code == 200, moved.text
    assert moved.json()["updated_by"] != marker["created_by"]
    assert c.patch(path + "/" + uid, json={"version": 1, "sample_index": 3400}).status_code == 409
    c.post("/api/auth/logout")
    c.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
    assert c.post(path, json=payload).json()["sample_index"] == 3250
    assert c.post(path, json=dict(payload, sample_index=3250)).status_code == 409
    assert c.request("DELETE", path + "/" + uid, json={"version": 2}).status_code == 204
    assert c.post(path, json=payload).json()["deleted_at"] is not None
    page = c.get(path, params={"start_sample": 0, "end_sample": 22500}).json()
    assert page["items"] == []
    assert (
        c.post(path, json=dict(payload, marker_uid=str(uuid4()), sample_index=True)).status_code
        == 422
    )


def test_marker_pagination_and_event_snapshot(setup):
    _, c, records = setup
    event = c.get("/api/settings/events").json()[0]
    path = url(records[0]).removesuffix("/playback") + "/markers"
    for index in [100, 200, 300]:
        assert (
            c.post(
                path,
                json=dict(
                    marker_uid=str(uuid4()),
                    event_uid=event["event_uid"],
                    event_version=event["version"],
                    sample_index=index,
                ),
            ).status_code
            == 201
        )
    params = dict(start_sample=0, end_sample=400, limit=1)
    ids = []
    while True:
        page = c.get(path, params=params).json()
        ids += [x["marker_uid"] for x in page["items"]]
        if not page["next_cursor"]:
            break
        params["cursor"] = page["next_cursor"]
    assert len(set(ids)) == 3
    assert (
        c.get(path, params=dict(start_sample=0, end_sample=400, cursor="invalid")).status_code
        == 422
    )


def test_deleted_definition_keeps_history_and_allows_edits(setup):
    _, c, records = setup
    event = c.get("/api/settings/events").json()[0]
    path = url(records[0]).removesuffix("/playback") + "/markers"
    payload = dict(
        marker_uid=str(uuid4()),
        event_uid=event["event_uid"],
        event_version=event["version"],
        sample_index=3084,
    )
    row = c.post(path, json=payload).json()
    c.post(
        "/api/settings/events/batch",
        json={"deleted": [{"event_uid": event["event_uid"], "version": event["version"]}]},
    )
    assert c.post(path, json=dict(payload, marker_uid=str(uuid4()))).status_code == 409
    moved = c.patch(path + "/" + row["marker_uid"], json={"version": 1, "sample_index": 3250})
    assert moved.status_code == 200
    assert moved.json()["event_name_snapshot"] == event["name"]
    assert (
        c.request("DELETE", path + "/" + row["marker_uid"], json={"version": 2}).status_code == 204
    )


@pytest.mark.parametrize("setup", [CONFIGURATIONS[:2]], indirect=True, ids=["two-records"])
def test_strict_boundaries_parent_cursor_and_uniqueness(setup):
    _, c, records = setup
    record, other_record = records
    events = c.get("/api/settings/events").json()
    path = url(record).removesuffix("/playback") + "/markers"
    payload = dict(
        marker_uid=str(uuid4()),
        event_uid=events[0]["event_uid"],
        event_version=events[0]["version"],
        sample_index=100,
    )
    assert c.post(path, json=payload).status_code == 201
    assert c.post(path, json=dict(payload, marker_uid=str(uuid4()))).status_code == 409
    assert (
        c.post(
            path, json=dict(payload, marker_uid=str(uuid4()), event_uid=events[1]["event_uid"])
        ).status_code
        == 201
    )
    for value in [-1, 22500, 1.5, True]:
        assert (
            c.post(
                path, json=dict(payload, marker_uid=str(uuid4()), sample_index=value)
            ).status_code
            == 422
        )
    assert (
        c.patch(
            url(other_record).removesuffix("/playback") + "/markers/" + payload["marker_uid"],
            json={"version": 1, "sample_index": 1},
        ).status_code
        == 404
    )
    params = dict(start_sample=0, end_sample=200, limit=1)
    first = c.get(path, params=params).json()
    second = c.get(path, params=dict(params, cursor=first["next_cursor"])).json()
    assert first["items"][0]["marker_uid"] != second["items"][0]["marker_uid"]
    assert (
        c.get(path, params=dict(params, end_sample=201, cursor=first["next_cursor"])).status_code
        == 422
    )
    assert c.get(path, params={"start_sample": 200, "end_sample": 200}).json()["items"] == []
    for start, end in [(-1, 10), (20, 10), (0, 22501)]:
        assert c.get(path, params={"start_sample": start, "end_sample": end}).status_code == 422


def test_competing_connections_accept_only_one_version(setup):
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy.orm import Session

    from eeg_backend.application.events import move_marker
    from eeg_backend.domain.events import EventError, MarkerMove
    from eeg_backend.infrastructure.persistence.database import build_engine

    settings, c, records = setup
    event = c.get("/api/settings/events").json()[0]
    path = url(records[0]).removesuffix("/playback") + "/markers"
    row = c.post(
        path,
        json=dict(
            marker_uid=str(uuid4()),
            event_uid=event["event_uid"],
            event_version=event["version"],
            sample_index=100,
        ),
    ).json()
    engine = build_engine(settings)

    def action(index):
        with Session(engine) as db:
            try:
                return move_marker(
                    db,
                    settings,
                    row["created_by"],
                    records[0][0],
                    records[0][1],
                    row["marker_uid"],
                    MarkerMove(version=1, sample_index=index),
                ).version
            except EventError as error:
                return error.status

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(action, [200, 300]))
    engine.dispose()
    assert sorted(results) == [2, 409]
