import test_playback

from eeg_backend.application.auth import create_user

setup = test_playback.setup
url = test_playback.url



def test_saved_examination_is_shared(setup):
    settings, client, records = setup
    create_user(settings, "second", "Other123456")
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "second", "password": "Other123456"})
    base = url(records[0])
    assert client.get(base).status_code == 200
    assert client.get(base.removesuffix("/playback")).status_code == 200
    assert client.get(base + "/samples", params={"start_sample": 0, "count": 1}).status_code == 200
    assert client.get(base.removesuffix("/playback") + "/download").status_code == 200
    client.post("/api/auth/logout")
    assert client.get(base).status_code == 401
