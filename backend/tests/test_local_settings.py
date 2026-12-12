import json
import sqlite3
from datetime import datetime
from ipaddress import IPv4Address, IPv4Interface
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from eeg_backend.application.auth import create_user
from eeg_backend.application.diagnostics import parse_event
from eeg_backend.infrastructure.devices import ab32
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.diagnostics import DiagnosticWriter
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
SCREEN = {
    "context_key": "[1920,1080,0,0,1]",
    "horizontal_px_per_mm": 4.5,
    "vertical_px_per_mm": None,
}
BOX = {"search_ip": "192.168.1.10", "search_port": 8712}


@pytest.fixture
def config(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "demo", "Demo123456")
    create_user(settings, "other", "Demo123456")
    return settings


@pytest.fixture
def client(config):
    with TestClient(create_app(config), headers=HEADERS) as instance:
        assert (
            instance.post(
                "/api/auth/login", json={"username": "demo", "password": "Demo123456"}
            ).status_code
            == 200
        )
        yield instance


def test_authentication_and_origin(config, client):
    with TestClient(create_app(config), headers=HEADERS) as guest:
        for path in ["screen-calibrations", "acquisition-box"]:
            assert guest.get(f"/api/settings/{path}").status_code == 401
        assert guest.put("/api/settings/screen-calibrations", json=SCREEN).status_code == 401
        assert (
            guest.post(
                "/api/settings/screen-calibrations/import", json={"items": [SCREEN]}
            ).status_code
            == 401
        )
        assert guest.put("/api/settings/acquisition-box", json=BOX).status_code == 401
        assert guest.delete("/api/settings/acquisition-box/pairing").status_code == 401
        response = guest.post("/api/settings/acquisition-box/impedance", json={"device_id": 1})
        assert response.status_code == 401
        impedance_session = f"/api/settings/acquisition-box/impedance/{uuid4()}"
        assert guest.get(impedance_session).status_code == 401
        assert guest.delete(impedance_session).status_code == 401
    assert (
        client.put(
            "/api/settings/acquisition-box", json=BOX, headers={"Origin": "https://invalid.test"}
        ).status_code
        == 403
    )


def test_shared_settings_persist_across_accounts_and_restart(config, client):
    assert client.get("/api/settings/screen-calibrations").json() == []
    saved = client.put("/api/settings/screen-calibrations", json=SCREEN)
    assert saved.status_code == 200, saved.text
    assert saved.json()["updated_by"] == 1
    box = client.put("/api/settings/acquisition-box", json=BOX)
    assert box.status_code == 200, box.text
    assert box.json()["paired_device_id"] is None
    with TestClient(create_app(config), headers=HEADERS) as other:
        other.post("/api/auth/login", json={"username": "other", "password": "Demo123456"})
        assert other.get("/api/settings/screen-calibrations").json() == [saved.json()]
        assert other.get("/api/settings/acquisition-box").json() == box.json()


def test_real_box_search_pair_replace_status_and_unpair(config, client, monkeypatch):
    from eeg_backend.domain.acquisition_box import Candidate

    box = "/api/settings/acquisition-box"
    discovery = box + "/search"
    pairing = box + "/pairing"
    status = box + "/status"
    first = Candidate(
        name="采集盒 A", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ip_address=IPv4Address("192.168.1.10"),
    )
    second = first.model_copy(update={
        "name": "采集盒 B", "serial_number": "AB_EEG_12345678",
        "udn": "uuid:aaaaaaaa-bbbb-cccc-dddd-ffffffffffff",
        "ip_address": IPv4Address("192.168.1.11"),
    })
    discovered = [first, second]
    received = []

    def discover(peer, **_options):
        received.append(peer)
        return [device for device in discovered if peer is None or peer == device.ip_address]

    def selection(device, previous_id=None):
        fields = device.model_dump(
            mode="json", include={"ip_address", "connection_port", "serial_number", "udn"}
        )
        return {**fields, "expected_paired_device_id": previous_id}

    monkeypatch.setattr(ab32, "discover", discover)
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: 71)
    monkeypatch.setattr(
        ab32, "diagnostic_read",
        lambda _, operation, **kwargs: {"board_connected": True}
        if operation == "overview" else {"connected": 0},
    )
    with TestClient(create_app(config), headers=HEADERS) as guest:
        assert guest.post(discovery, json={}).status_code == 401
    assert client.post(
        discovery, json={}, headers={"Origin": "https://invalid.test"}
    ).status_code == 403
    assert client.post(discovery, json={"connection_port": 7000}).status_code == 422
    records = client.get("/api/devices").json()
    automatic = client.post(discovery, json={})
    assert automatic.json() == [device.model_dump(mode="json") for device in discovered]
    manual = client.post(discovery, json={"ip_address": str(first.ip_address)})
    assert manual.json() == [first.model_dump(mode="json")]
    assert received == [None, first.ip_address]
    assert client.get("/api/devices").json() == records

    paired = client.post(pairing, json=selection(first))
    assert paired.status_code == 200, paired.text
    result = paired.json()
    assert result["battery_pct"] == 71
    first_id = result["settings"]["paired_device_id"]
    assert result["device"]["id"] == first_id
    assert result["device"]["ip_address"] == str(first.ip_address)
    assert result["device"].get("ab32_udn") == first.udn
    assert client.post(pairing, json=selection(first)).json() == result

    def battery_timeout(_, **_options):
        raise ab32.DeviceNetworkError("battery timed out", reason="timeout")

    with monkeypatch.context() as battery_probe:
        battery_probe.setattr(ab32, "battery", battery_timeout)
        without_battery = client.post(pairing, json=selection(first))
        assert without_battery.status_code == 200
        assert without_battery.json() == {**result, "battery_pct": None}
    assert client.post(status, json={"include_battery": True}).json() == {
        "device_id": first_id, "online": True, "board_connected": True,
        "tcp_connected": False, "battery_pct": 71,
    }

    with monkeypatch.context() as timeout:
        def probe_timeout(_, **_options):
            raise ab32.DeviceNetworkError("description timed out", reason="timeout")

        timeout.setattr(ab32, "discover", probe_timeout)
        assert client.post(status, json={"include_battery": True}).json() == {
            "device_id": first_id, "online": None, "board_connected": None,
            "tcp_connected": None, "battery_pct": None,
        }
    moved = first.model_copy(update={"ip_address": IPv4Address("192.168.1.12")})
    discovered[0] = moved
    renewed = client.post(pairing, json=selection(moved, first_id))
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["device"]["id"] == first_id
    assert renewed.json()["device"]["ip_address"] == str(moved.ip_address)
    wrong_identity = moved.model_copy(update={"udn": "uuid:aaaaaaaa-bbbb-cccc-dddd-111111111111"})
    discovered[0] = wrong_identity
    assert client.post(status, json={"include_battery": True}).json() == {
        "device_id": first_id, "online": False, "board_connected": None,
        "tcp_connected": None, "battery_pct": None,
    }
    assert client.post(pairing, json=selection(wrong_identity, first_id)).status_code == 409
    discovered[0] = moved
    moved_again = moved.model_copy(update={"ip_address": IPv4Address("192.168.1.13")})
    discovered[0] = moved_again
    assert client.post(pairing, json=selection(moved_again)).status_code == 409
    assert client.post(pairing, json=selection(moved_again, first_id)).status_code == 200

    assert client.post(pairing, json=selection(second)).status_code == 409
    tampered = {**selection(second, first_id), "udn": first.udn}
    assert client.post(pairing, json=tampered).status_code == 409
    assert client.get(box).json() == result["settings"]
    assert len(client.get("/api/devices").json()) == len(records) + 1
    replaced = client.post(pairing, json=selection(second, first_id))
    assert replaced.status_code == 200, replaced.text
    second_id = replaced.json()["device"]["id"]
    assert second_id != first_id
    assert client.delete(pairing, params={"expected_paired_device_id": first_id}).status_code == 409
    discovered.clear()
    assert client.post(status, json={}).json() == {
        "device_id": second_id, "online": False, "board_connected": None,
        "tcp_connected": None, "battery_pct": None,
    }
    assert client.delete(pairing, params={"expected_paired_device_id": second_id}).json()[
        "paired_device_id"
    ] is None
    assert {first_id, second_id} <= {item["id"] for item in client.get("/api/devices").json()}

    manual_device = {
        "name": "已登记设备", "device_type": "Other", "serial_number": "AB_EEG_FEDC1234",
        "channel_count": 32, "default_sample_rate": 1000,
    }
    registered = client.post("/api/devices", json=manual_device)
    assert registered.status_code == 201
    same_serial = first.model_copy(update={
        "serial_number": manual_device["serial_number"],
        "udn": "uuid:aaaaaaaa-bbbb-cccc-dddd-222222222222",
    })
    discovered.append(same_serial)
    assert client.post(pairing, json=selection(same_serial)).status_code == 409
    assert client.get(box).json()["paired_device_id"] is None
    assert client.put(f"/api/devices/{first_id}", json=manual_device).status_code == 409


def test_acquisition_box_status_uses_board_and_tcp_state(config, client, monkeypatch):
    from eeg_backend.domain.acquisition_box import Candidate

    root = "/api/settings/acquisition-box"
    device = Candidate(
        name="AB-32", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ip_address=IPv4Address("192.168.1.10"),
    )
    states = iter([
        {"board_connected": False, "connected": 0},
        {"board_connected": True, "connected": 0},
        {"board_connected": True, "connected": 1},
    ])
    current = {"board_connected": False, "connected": 0}
    monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device])
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: 71)
    def diagnostic_read(_, operation, **_options):
        if operation == "overview":
            current.update(states.__next__())
            return {"board_connected": current["board_connected"]}
        if operation == "tcp_status":
            return {"connected": current["connected"]}
        raise AssertionError(operation)

    monkeypatch.setattr(ab32, "diagnostic_read", diagnostic_read)
    pairing = device.model_dump(mode="json", exclude={"name", "device_type"})
    pairing["expected_paired_device_id"] = None
    paired = client.post(root + "/pairing", json=pairing)
    assert paired.status_code == 200, paired.text
    device_id = paired.json()["device"]["id"]

    for expected in (
        {
            "device_id": device_id, "online": False, "board_connected": False,
            "tcp_connected": False, "battery_pct": None,
        },
        {
            "device_id": device_id, "online": True, "board_connected": True,
            "tcp_connected": False, "battery_pct": 71,
        },
        {
            "device_id": device_id, "online": True, "board_connected": True,
            "tcp_connected": True, "battery_pct": 71,
        },
    ):
        assert client.post(root + "/status", json={"include_battery": True}).json() == expected


@pytest.mark.parametrize(
    "failure", [None, "bad_window", "stop_unconfirmed", "streaming", "abandoned"],
)
def test_impedance_updates_continuously_until_stopped(client, monkeypatch, failure):
    from eeg_backend.application import impedance
    from eeg_backend.domain.acquisition_box import Candidate

    monkeypatch.setattr(impedance, "POLL_INTERVAL", 0.03)
    monkeypatch.setattr(impedance, "CLIENT_TIMEOUT", 0.6)
    root = "/api/settings/acquisition-box"
    path = root + "/impedance"
    values = {"device_id": 1, "session_id": str(uuid4())}
    assert client.post(path, json=values).status_code == 409
    device = Candidate(
        name="AB-32", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ip_address=IPv4Address("192.168.1.10"),
    )
    monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device])
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: None)
    selection = device.model_dump(mode="json", exclude={"name", "device_type"})
    paired = client.post(root + "/pairing", json={**selection, "expected_paired_device_id": None})
    assert paired.status_code == 200, paired.text
    values["device_id"] = paired.json()["device"]["id"]
    session_path = f"{path}/{values['session_id']}"
    calls = []
    enabled = False
    sequence = 7
    rejected_stop = False

    def read_control(ip, path):
        nonlocal enabled, sequence, rejected_stop
        assert ip == device.ip_address
        calls.append(path)
        if path.startswith("/excitation?"):
            if path.endswith("0") and failure == "stop_unconfirmed" and not rejected_stop:
                rejected_stop = True
                return b'{"excitation":"on"}'
            enabled = path.endswith("1")
            return json.dumps({"excitation": "on" if enabled else "off"}).encode()
        assert path == "/impedance"
        if enabled:
            sequence += 1
        return json.dumps({
            "excitation": "on" if enabled else "off",
            "streaming": failure == "streaming", "adc_running": enabled,
            "window_seq": sequence,
            "kohm": [50.0, 50.1, 100.0, 100.1] + [None] * (
                27 if enabled and failure == "bad_window" else 28
            ),
            "state": ["BAD"] * 4 + ["OPEN"] * 28,
        }).encode()

    monkeypatch.setattr(ab32, "read_control", read_control)
    assert client.post(path, json={**values, "ip_address": "192.168.1.1"}).status_code == 422
    wrong_device = {**values, "device_id": values["device_id"] + 1}
    assert client.post(path, json=wrong_device).status_code == 409
    with monkeypatch.context() as patch:
        patch.setattr(client.app.state.impedance, "firmware_busy", lambda: True)
        assert client.post(path, json=values).status_code == 409
    assert not calls
    assert client.post(path, json=values).status_code == 202

    def wait_for_window(after):
        deadline = monotonic() + 2
        while monotonic() < deadline:
            response = client.get(session_path)
            if response.status_code != 200:
                return response
            reading = response.json()["reading"]
            if reading and reading["window_seq"] > after:
                return response
            sleep(0.01)
        pytest.fail("No new impedance window")

    first = wait_for_window(7)
    if failure == "streaming":
        assert first.status_code == 409
        assert calls == ["/impedance"]
        return
    if failure == "bad_window":
        assert first.status_code == 424
    else:
        assert first.status_code == 200, first.text
        reading = first.json()["reading"]
        assert reading["kohm"][:4] == [50.0, 50.1, 100.0, 100.1]
        assert reading["state"][4] == "OPEN"
        assert wait_for_window(reading["window_seq"]).status_code == 200
        assert enabled and "/excitation?on=0" not in calls
        assert client.post(path, json=values).status_code == 202
        assert client.post(path, json={**values, "session_id": str(uuid4())}).status_code == 409
        assert client.get("/api/acquisition/sessions/exit-status").json() == {
            "active": True, "impedance": True,
        }
        prepare = {
            "request_key": str(uuid4()), "patient_id": "1", "device_id": values["device_id"],
            "channel_count": 8, "sample_rate_hz": 250, "gain": 12, "reference": "ears",
        }
        assert client.post("/api/acquisition/sessions", json=prepare).status_code == 409
    if failure == "abandoned":
        deadline = monotonic() + 2
        while enabled and monotonic() < deadline:
            sleep(0.02)
        assert not enabled
    else:
        result = client.delete(session_path)
        if failure == "stop_unconfirmed":
            assert result.status_code == 424
            assert "未能确认阻抗激励已关闭" in result.json()["detail"]
            assert enabled
            result = client.delete(session_path)
        assert result.status_code == 204, result.text
    assert calls[:2] == ["/impedance", "/excitation?on=1"]
    assert calls[-1] == "/excitation?on=0"
    assert not enabled
    assert client.get("/api/acquisition/sessions/exit-status").json() == {"active": False}


@pytest.mark.parametrize("status_input", [{"include_battery": True}, {"confirm_only": True}])
def test_acquisition_box_status_state_probe_failure_is_unknown(
    config, client, monkeypatch, status_input,
):
    from eeg_backend.domain.acquisition_box import Candidate

    root = "/api/settings/acquisition-box"
    device = Candidate(
        name="AB-32", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ip_address=IPv4Address("192.168.1.10"),
    )
    monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device])
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: 71)

    def diagnostic_read(_, operation, **_options):
        if operation == "overview":
            raise ab32.DeviceNetworkError("state timed out", reason="timeout")
        raise AssertionError(operation)

    monkeypatch.setattr(ab32, "diagnostic_read", diagnostic_read)
    pairing = device.model_dump(mode="json", exclude={"name", "device_type"})
    pairing["expected_paired_device_id"] = None
    paired = client.post(root + "/pairing", json=pairing)
    assert paired.status_code == 200, paired.text

    assert client.post(root + "/status", json=status_input).json() == {
        "device_id": paired.json()["device"]["id"], "online": None,
        "board_connected": None, "tcp_connected": None, "battery_pct": None,
    }


def test_acquisition_box_status_tcp_failure_preserves_board(config, client, monkeypatch):
    from eeg_backend.domain.acquisition_box import Candidate

    root = "/api/settings/acquisition-box"
    device = Candidate(
        name="AB-32", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ip_address=IPv4Address("192.168.1.10"),
    )
    monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device])
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: 71)

    def diagnostic_read(_, operation, **_options):
        if operation == "overview":
            return {"board_connected": True}
        raise ab32.DeviceNetworkError("tcp state timed out", reason="timeout")

    monkeypatch.setattr(ab32, "diagnostic_read", diagnostic_read)
    pairing = device.model_dump(mode="json", exclude={"name", "device_type"})
    pairing["expected_paired_device_id"] = None
    paired = client.post(root + "/pairing", json=pairing)
    assert paired.status_code == 200, paired.text

    assert client.post(root + "/status", json={"include_battery": True}).json() == {
        "device_id": paired.json()["device"]["id"], "online": True,
        "board_connected": True, "tcp_connected": None, "battery_pct": None,
    }


@pytest.mark.parametrize("confirm_only", [True, False])
def test_acquisition_box_status_reuses_route_and_logs_each_read(
    config, client, monkeypatch, confirm_only,
):
    from eeg_backend.application import acquisition_box
    from eeg_backend.domain import acquisition_box as box_domain

    root = "/api/settings/acquisition-box"
    probe_id = uuid4().hex if confirm_only else None
    serial = "AB_EEG_1234ABCD"
    udn = "uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    interface = IPv4Interface("192.168.1.2/24")
    now = 100.0
    route_delay = 0.0
    route_checks = 0
    reads = []

    def advance(seconds):
        nonlocal now
        now += seconds

    def local_interfaces():
        nonlocal route_checks
        route_checks += 1
        advance(route_delay)
        return [interface]

    def read_device(peer, source, path, deadline, **_options):
        assert (peer, source) == (IPv4Address("192.168.1.10"), interface.ip)
        assert now < deadline
        reads.append((path, deadline))
        advance(0.125)
        return {
            "/description.xml": f"""<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
              <deviceType>{ab32.SEARCH_TARGET}</deviceType><manufacturer>YanShiTech</manufacturer>
              <modelName>AB-32</modelName><serialNumber>{serial}</serialNumber><UDN>{udn}</UDN>
            </device></root>""".encode(),
            "/all": b'{"board_connected":true}',
            "/tcp": b'{"connected":0}',
            "/battery": b'{"battery_mv":4000,"battery_pct":71}',
        }[path]

    monkeypatch.setattr(ab32, "local_interfaces", local_interfaces)
    monkeypatch.setattr(ab32, "read_device", read_device)
    paired = client.post(root + "/pairing", json={
        "ip_address": "192.168.1.10", "serial_number": serial, "udn": udn,
        "expected_paired_device_id": None,
    })
    assert paired.status_code == 200, paired.text
    device_id = paired.json()["device"]["id"]

    clock = SimpleNamespace(monotonic=lambda: now, sleep=advance)
    monkeypatch.setattr(ab32, "time", clock)
    monkeypatch.setattr(acquisition_box, "time", clock)
    monkeypatch.setattr(box_domain, "monotonic", clock.monotonic)
    log_dir = config.data_dir / "logs"
    writer = DiagnosticWriter(log_dir, uuid4().hex, "1.0.0")
    monkeypatch.setattr(client.app.state, "diagnostics", writer)
    try:
        now = 100.0
        route_checks = 0
        reads.clear()
        route_delay = 4.125 if confirm_only else 0.250
        body = {"confirm_only": True, "probe_id": probe_id} if confirm_only else {
            "include_battery": True,
        }
        response = client.post(root + "/status", json=body)
        assert response.status_code == 200, response.text
        assert response.json() == {
            "device_id": device_id, "online": True, "board_connected": True,
            "tcp_connected": None if confirm_only else False,
            "battery_pct": None if confirm_only else 71,
        }
        assert route_checks == 1
        expected_paths = ["/description.xml", "/all"]
        if confirm_only:
            assert [deadline for _, deadline in reads] == [107.0, 107.0]
            assert client.post(root + "/connection-event", json={
                "device_id": device_id, "state": "connected", "probe_id": probe_id,
            }).status_code == 204
        else:
            expected_paths.extend(["/tcp", "/battery"])
        assert [path for path, _ in reads] == expected_paths
    finally:
        writer.close()

    content = "".join(path.read_text() for path in sorted(log_dir.glob("backend-*.jsonl")))
    assert serial not in content and udn not in content
    status, *connection = (
        parse_event(line, "backend")[1]["details"] for line in content.splitlines()
    )
    assert status["route"]["elapsed_ms"] == (4125 if confirm_only else 250)
    assert status["identity"]["elapsed_ms"] >= 125
    assert status["overview"]["elapsed_ms"] == 125
    if confirm_only:
        assert status["probe_id"] == connection[0]["probe_id"] == probe_id
        assert "tcp_status" not in status and "battery" not in status
    else:
        assert status["tcp_status"]["elapsed_ms"] == status["battery"]["elapsed_ms"] == 125


def test_acquisition_box_diagnostics_persist_and_exclude_raw_device_data(config, monkeypatch):
    from eeg_backend.domain.acquisition_box import Candidate

    box = "/api/settings/acquisition-box"
    device = Candidate(
        name="untrusted-device-name", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ip_address=IPv4Address("192.168.1.10"),
    )
    pairing = device.model_dump(mode="json", exclude={"name", "device_type"})
    pairing["expected_paired_device_id"] = None
    monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device])
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: 71)
    monkeypatch.setattr(
        ab32, "diagnostic_read",
        lambda _, operation, **kwargs: {"board_connected": True}
        if operation == "overview" else {"connected": 0},
    )
    transition = box + "/connection-event"
    log_dir = config.database_path.parent / "logs"
    writer = DiagnosticWriter(log_dir, "a" * 32, "1.0.0")
    try:
        with TestClient(create_app(config, diagnostic_writer=writer), headers=HEADERS) as browser:
            unauthorized = browser.post(transition, json={"state": "connected", "device_id": 1})
            assert unauthorized.status_code == 401
            login = browser.post(
                "/api/auth/login", json={"username": "demo", "password": "Demo123456"},
            )
            assert login.status_code == 200
            assert browser.post(box + "/search", json={}).status_code == 200
            paired = browser.post(box + "/pairing", json=pairing)
            device_id = paired.json()["device"]["id"]
            reading = browser.post(box + "/status", json={"include_battery": True})
            assert reading.json()["battery_pct"] == 71
            assert browser.post(box + "/status", json={}).json()["online"] is True
            monkeypatch.setattr(
                ab32, "diagnostic_read",
                lambda _, operation, **kwargs: {"board_connected": False}
                if operation == "overview" else {"connected": 0},
            )
            assert browser.post(box + "/status", json={}).json()["online"] is False

            def no_route(_, **_options):
                raise ab32.DeviceAddressError("untrusted-error-detail")

            monkeypatch.setattr(ab32, "discover", no_route)
            assert browser.post(box + "/status", json={}).json()["online"] is False
            manual = browser.post(box + "/search", json={"ip_address": "192.168.1.10"})
            assert manual.status_code == 422
            disconnected = browser.post(
                transition, json={"state": "probe_lost", "device_id": device_id},
            )
            assert disconnected.status_code == 204
            invalid = browser.post(transition, json={"state": "invalid", "device_id": device_id})
            assert invalid.status_code == 422
            extra = browser.post(transition, json={
                "state": "connected", "device_id": device_id, "extra": "secret",
            })
            assert extra.status_code == 422
            ignored = browser.delete(
                box + "/pairing", params={"expected_paired_device_id": device_id},
            )
            assert ignored.status_code == 200
    finally:
        writer.close()

    content = "".join(path.read_text() for path in sorted(log_dir.glob("backend-*.jsonl")))
    for private_value in (
        device.name, device.serial_number, device.udn, "untrusted-error-detail", "Demo123456",
    ):
        assert private_value not in content
    events = [json.loads(line) for line in content.splitlines()]
    assert [event["event_code"] for event in events] == [
        "acquisition_box_search", "acquisition_box_pairing", "acquisition_box_status",
        "acquisition_box_status", "acquisition_box_status",
        "acquisition_box_search", "acquisition_box_connection",
        "acquisition_box_unpair",
    ]
    assert all(
        datetime.fromisoformat(event["occurred_at"]).utcoffset() is not None for event in events
    )
    details = [event["details"] for event in events]
    assert details[0]["mode"] == "automatic"
    assert details[0]["count"] == 1
    assert details[1]["device_id"] == device_id
    assert details[1]["battery_pct"] == 71
    assert details[2]["battery_pct"] == 71
    assert details[3]["reason"] == "offline"
    assert details[4]["reason"] == "off_link"
    assert details[5]["ip_address"] == "192.168.1.10"
    assert details[5]["reason"] == "off_link"
    assert details[6] == {"state": "probe_lost", "device_id": device_id}
    assert details[7]["reason"] == "success"
    assert [parse_event(line, "backend")[1]["details"] for line in content.splitlines()] == details


def test_box_read_timings_reach_the_file_after_retry(config, monkeypatch):
    from collections import Counter
    from time import sleep

    root = "/api/settings/acquisition-box"
    udn = "uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    serial = "AB_EEG_1234ABCD"
    source = IPv4Address("192.168.1.2")
    monkeypatch.setattr(ab32, "_route", lambda *args: source)
    monkeypatch.setattr(ab32, "local_interfaces", lambda: [])
    counts = Counter()
    failures = {}
    battery_body = b'{"battery_mv":4000,"battery_pct":71}'
    overview_body = b'{"board_connected":true}'

    def read_device(peer, local, path, deadline, **options):
        counts[path] += 1
        phase = failures.get((path, counts[path]))
        if phase:
            raise ab32.DeviceNetworkError(
                "private device response", reason="timeout", timeout_phase=phase,
            )
        sleep(0.012)
        if path == "/battery":
            return battery_body
        if path == "/all":
            return overview_body
        if path == "/tcp":
            return b'{"connected":0}'
        return f"""<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
          <deviceType>{ab32.SEARCH_TARGET}</deviceType><manufacturer>YanShiTech</manufacturer>
          <modelName>AB-32</modelName><serialNumber>{serial}</serialNumber><UDN>{udn}</UDN>
        </device></root>""".encode()

    monkeypatch.setattr(ab32, "read_device", read_device)
    with sqlite3.connect(config.database_path) as db:
        db.execute("UPDATE users SET role = 'admin' WHERE username = 'demo'")
    log_dir = config.database_path.parent / "logs"
    writer = DiagnosticWriter(log_dir, "a" * 32, "1.0.0")
    try:
        with TestClient(create_app(config, diagnostic_writer=writer), headers=HEADERS) as browser:
            assert browser.post("/api/auth/login", json={
                "username": "demo", "password": "Demo123456",
            }).status_code == 200
            paired = browser.post(root + "/pairing", json={
                "ip_address": "192.168.1.10", "serial_number": serial, "udn": udn,
                "expected_paired_device_id": None,
            })
            assert paired.status_code == 200, paired.text

            counts.clear()
            failures.update({("/battery", 1): "response_headers"})
            manual = browser.post(root + "/diagnostics/battery")
            assert manual.status_code == 200, manual.text
            assert manual.json()["data"]["battery_pct"] == 71
            counts.clear()
            assert browser.post(root + "/diagnostics/battery").json()["data"]["battery_pct"] == 71
            assert counts["/battery"] == 2

            battery_body = b'{"battery_mv":0,"battery_pct":71}'
            assert browser.post(root + "/diagnostics/battery").status_code == 200
            battery_body = b'{"battery_mv":4000,"battery_pct":71}'

            counts.clear()
            failures.update({
                ("/description.xml", 1): "tcp_connect", ("/battery", 2): "response_body",
            })
            poll = browser.post(root + "/status", json={"include_battery": True})
            assert poll.json()["online"] is True
            assert poll.json()["battery_pct"] is None

            counts.clear()
            failures.update({("/description.xml", 2): "response_headers"})
            assert browser.post(root + "/diagnostics/battery").status_code == 424

            counts.clear()
            failures.clear()
            overview_body = b'{"board_connected":false}'
            assert browser.post(root + "/diagnostics/overview").json()["data"] == {
                "board_connected": False,
            }

            counts.clear()
            failures.update({("/all", 1): "response_headers", ("/all", 2): "response_body"})
            assert browser.post(root + "/diagnostics/overview").status_code == 424
    finally:
        writer.close()

    content = "".join(path.read_text() for path in sorted(log_dir.glob("backend-*.jsonl")))
    assert all(value not in content for value in (serial, udn, "private device response"))
    events = [parse_event(line, "backend")[1] for line in content.splitlines()]
    (
        paired_log, manual_log, invalid_battery_log, poll_log, failed_log,
        offline_overview_log, overview_log,
    ) = [row["details"] for row in events]
    for details in (paired_log, manual_log):
        assert details["identity"]["elapsed_ms"] >= 12
        assert details["battery"]["elapsed_ms"] >= 12
    assert events[1]["event_code"] == "acquisition_box_battery_diagnostic"
    assert manual_log["reason"] == "success"
    assert manual_log["device_id"] == paired.json()["device"]["id"]
    assert manual_log["battery"]["retry_count"] == 1
    assert manual_log["battery"]["timeout_phases"] == ["response_headers"]
    assert invalid_battery_log["reason"] == "invalid_battery"
    assert poll_log["identity"]["retry_count"] == 1
    assert poll_log["identity"]["timeout_phases"] == ["tcp_connect"]
    assert poll_log["battery"]["retry_count"] == 1
    assert poll_log["battery"]["timeout_phases"] == ["response_headers", "response_body"]
    assert poll_log["battery_reason"] == "timeout"
    assert failed_log["reason"] == "timeout"
    assert failed_log["identity"]["timeout_phases"] == ["tcp_connect", "response_headers"]
    assert "battery" not in failed_log
    assert offline_overview_log["reason"] == "offline"
    assert events[-1]["event_code"] == "acquisition_box_diagnostic"
    assert overview_log["operation"] == "overview"
    assert overview_log["reason"] == "timeout"
    assert overview_log["diagnostic"]["retry_count"] == 1
    assert overview_log["diagnostic"]["timeout_phases"] == ["response_headers", "response_body"]


def test_box_diagnostics_supports_fixed_reads_and_filters_secrets(config, client, monkeypatch):
    from eeg_backend.domain.acquisition_box import Candidate

    root = "/api/settings/acquisition-box"
    path = root + "/diagnostics"
    ip = IPv4Address("192.168.1.10")
    device = Candidate(name="AB-32", serial_number="AB_EEG_1234ABCD", ip_address=ip,
                       udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device])
    monkeypatch.setattr(ab32, "battery", lambda _, **kwargs: 62)
    calls = []

    def diagnostic_read(peer, resource, **_options):
        calls.append((peer, resource))
        return {
            "/all": (
                b'{"ota_token": "do-not-print", "board_connected": false, '
                b'"version": "v1.0.1", "sample_rate": 1000}'
            ),
            "/log": b'device ready\npassword=do-not-print\n',
        }[resource]

    monkeypatch.setattr(ab32, "_read_direct", diagnostic_read)
    with sqlite3.connect(config.database_path) as db:
        db.execute("UPDATE users SET role = 'admin' WHERE username = 'other'")
    assert client.post(path + "/overview").status_code == 403
    with TestClient(create_app(config), headers=HEADERS) as admin:
        assert admin.post("/api/auth/login", json={
            "username": "other", "password": "Demo123456",
        }).status_code == 200
        assert admin.post(path + "/overview").status_code == 409
        pair = device.model_dump(mode="json", exclude={"name", "device_type"})
        paired = admin.post(root + "/pairing", json={**pair, "expected_paired_device_id": None})
        assert paired.is_success
        assert admin.post(path + "/start_stream").status_code == 422
        overview = admin.post(path + "/overview")
        assert overview.json()["data"] == {
            "board_connected": False, "version": "v1.0.1", "sample_rate": 1000,
        }
        log = admin.post(path + "/device_log")
        assert "device ready" in log.text and "do-not-print" not in log.text
        monkeypatch.setattr(ab32, "discover", lambda _, **kwargs: [device.model_copy(update={
            "serial_number": "AB_EEG_99999999",
        })])
        assert admin.post(path + "/overview").status_code == 409
    assert calls == [(ip, "/all"), (ip, "/log")]


def test_bandpass_presets_are_shared_and_limited(config, client):
    path = "/api/settings/bandpass-presets"
    name = "常规脑电" * 5
    preset = {"name": f"  {name}  ", "low_hz": 0.5, "high_hz": 70, "bandpass_order": 3}
    assert client.get(path).json() == []
    for invalid_name in ("  ", f" {name}加 "):
        assert client.post(path, json={**preset, "name": invalid_name}).status_code == 422
    assert client.post(path, json={**preset, "low_hz": 80}).status_code == 422
    for invalid_order in (0, 5, True, 1.5, "2", None):
        invalid = {**preset, "bandpass_order": invalid_order}
        assert client.post(path, json=invalid).status_code == 422
    rejected = client.post(path, json=preset, headers={"Origin": "https://invalid.test"})
    assert rejected.status_code == 403
    response = client.post(path, json=preset)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["name"] == name
    assert saved["bandpass_order"] == 3
    assert client.post(path, json=preset).json() == saved
    assert client.post(path, json={**preset, "high_hz": 30}).status_code == 409
    assert client.post(path, json={**preset, "bandpass_order": 1}).status_code == 409
    with TestClient(create_app(config), headers=HEADERS) as other:
        assert other.get(path).status_code == 401
        assert other.post(path, json=preset).status_code == 401
        other.post("/api/auth/login", json={"username": "other", "password": "Demo123456"})
        assert other.get(path).json() == [saved]
        for number in range(9):
            assert other.post(path, json={**preset, "name": f"方案 {number}"}).status_code == 201
    assert len(client.get(path).json()) == 10
    assert client.post(path, json={**preset, "name": "超额方案"}).status_code == 409


def test_bandpass_preset_migration_preserves_existing_name_and_order(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, revision="0024_ab32_device_identity")
    name = "旧" * 40
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO bandpass_presets (name, low_hz, high_hz) VALUES (?, ?, ?)",
            (name, 0.5, 70),
        )
    initialize_database(settings)
    create_user(settings, "demo", "Demo123456")
    with TestClient(create_app(settings), headers=HEADERS) as client:
        client.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        response = client.get("/api/settings/bandpass-presets")
        assert response.status_code == 200
        assert response.json() == [
            {"id": 1, "name": name, "low_hz": 0.5, "high_hz": 70, "bandpass_order": 4},
        ]


def test_context_canonicalization_and_import_never_overwrite(client):
    assert client.put("/api/settings/screen-calibrations", json=SCREEN).status_code == 200
    duplicate = SCREEN | {"context_key": "[1920, 1080, 0, 0, 1.0]", "horizontal_px_per_mm": 6}
    legacy = SCREEN | {
        "context_key": "[1280,720,-1280,0,2]",
        "horizontal_px_per_mm": None,
        "vertical_px_per_mm": 5,
    }
    imported = client.post(
        "/api/settings/screen-calibrations/import", json={"items": [duplicate, legacy]}
    )
    assert imported.status_code == 200, imported.text
    rows = {item["context_key"]: item for item in imported.json()}
    assert len(rows) == 2
    assert rows[SCREEN["context_key"]]["horizontal_px_per_mm"] == 4.5
    assert rows[legacy["context_key"]]["horizontal_px_per_mm"] is None
    assert rows[legacy["context_key"]]["vertical_px_per_mm"] == 5


@pytest.mark.parametrize(
    "overrides",
    [
        {"horizontal_px_per_mm": 0},
        {"vertical_px_per_mm": 16},
        {"horizontal_px_per_mm": "4"},
        {"vertical_px_per_mm": True},
        {"context_key": "a"},
        {"context_key": "[0,1080,0,0,1]"},
        {"context_key": "[1920,1080,0,0,0]"},
        {"context_key": "[1920,1080,0,0,1,2]"},
        {"context_key": "[true,1080,0,0,1]"},
        {"updated_by": 2},
    ],
)
def test_invalid_calibration_rejected_without_overwrite(client, overrides):
    saved = client.put("/api/settings/screen-calibrations", json=SCREEN).json()
    assert (
        client.put("/api/settings/screen-calibrations", json=SCREEN | overrides).status_code == 422
    )
    assert client.get("/api/settings/screen-calibrations").json() == [saved]


@pytest.mark.parametrize(
    "values",
    [
        {"search_ip": "bad", "search_port": 8712},
        {"search_ip": "127.0.0.1", "search_port": 0},
        {"search_ip": "127.0.0.1", "search_port": 65536},
        {"search_ip": "127.0.0.1", "search_port": "8712"},
        {"search_ip": None, "search_port": 8712},
        {"search_ip": "127.0.0.1", "search_port": None},
        BOX | {"paired_device_id": 1},
        BOX | {"updated_at": 0},
    ],
)
def test_invalid_box_rejected(client, values):
    assert client.put("/api/settings/acquisition-box", json=BOX).status_code == 200
    previous = client.get("/api/settings/acquisition-box").json()
    assert client.put("/api/settings/acquisition-box", json=values).status_code == 422
    assert client.get("/api/settings/acquisition-box").json() == previous


def test_ipv6_normalization_clear_and_unpair(client):
    result = client.put(
        "/api/settings/acquisition-box", json={"search_ip": " 2001:0db8::1 ", "search_port": 65535}
    )
    assert result.status_code == 200
    assert result.json()["search_ip"] == "2001:db8::1"
    assert client.delete("/api/settings/acquisition-box/pairing").status_code == 200
    assert client.get("/api/settings/acquisition-box").json()["search_port"] == 65535
    assert (
        client.put(
            "/api/settings/acquisition-box", json={"search_ip": " ", "search_port": None}
        ).json()["search_ip"]
        is None
    )


def test_failed_save_rolls_back_and_does_not_leak_sql(client, config):
    previous = client.put("/api/settings/acquisition-box", json=BOX).json()
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "CREATE TRIGGER reject_box BEFORE UPDATE ON acquisition_box_settings "
            "BEGIN SELECT RAISE(ABORT, 'private failure'); END"
        )
    response = client.put("/api/settings/acquisition-box", json=BOX | {"search_port": 9999})
    assert response.status_code == 500
    assert response.json()["code"] == "database_error"
    assert "private" not in response.text
    assert client.get("/api/settings/acquisition-box").json() == previous


def test_migration_preserves_old_device_and_enforces_constraints(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0015_playback_event_markers")
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO devices "
            "(name,device_type,channel_count,default_sample_rate,created_at,updated_at) "
            "VALUES ('existing','test',16,250,1,1)"
        )
    initialize_database(settings)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("SELECT name,connection_port FROM devices").fetchall() == [
            ("existing", None)
        ]
        assert db.execute("SELECT * FROM acquisition_box_settings").fetchone() == (
            1,
            None,
            None,
            None,
            None,
            None,
            None,
        )
        for statement in [
            "INSERT INTO acquisition_box_settings(id) VALUES(2)",
            "UPDATE acquisition_box_settings SET search_ip='127.0.0.1'",
            "UPDATE acquisition_box_settings SET paired_device_id=1",
            "UPDATE devices SET connection_port=65536",
            "INSERT INTO "
            "screen_calibrations(context_key,horizontal_px_per_mm,updated_at) VALUES('x',0,1)",
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement)
        db.execute("UPDATE acquisition_box_settings SET paired_device_id=1,paired_at=1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM devices WHERE id=1")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_scale_bounds_and_calibration_failure(client, config):
    for scale in [96 / 25.4 * 0.7, 96 / 25.4 * 4]:
        assert (
            client.put(
                "/api/settings/screen-calibrations", json=SCREEN | {"horizontal_px_per_mm": scale}
            ).status_code
            == 200
        )
    previous = client.get("/api/settings/screen-calibrations").json()
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "CREATE TRIGGER reject_screen BEFORE UPDATE ON screen_calibrations "
            "BEGIN SELECT RAISE(ABORT, 'private failure'); END"
        )
    response = client.put("/api/settings/screen-calibrations", json=SCREEN)
    assert response.status_code == 500
    assert response.json()["code"] == "database_error"
    assert client.get("/api/settings/screen-calibrations").json() == previous


def test_device_port_is_optional_validated_and_not_cleared_by_legacy_editor(client):
    device = {
        "name": "端口设备",
        "device_type": "test",
        "channel_count": 16,
        "default_sample_rate": 250,
        "connection_port": 8712,
    }
    created = client.post("/api/devices", json=device)
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["connection_port"] == 8712
    legacy = {key: value for key, value in device.items() if key != "connection_port"}
    assert client.put(f"/api/devices/{row['id']}", json=legacy).json()["connection_port"] == 8712
    assert (
        client.put(
            f"/api/devices/{row['id']}", json=device | {"connection_port": 65536}
        ).status_code
        == 422
    )
    assert (
        client.put(f"/api/devices/{row['id']}", json=device | {"connection_port": None}).json()[
            "connection_port"
        ]
        is None
    )


def test_import_rolls_back_whole_batch_and_metadata_survives_user_deletion(client, config):
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "CREATE TRIGGER reject_import BEFORE INSERT ON screen_calibrations "
            "WHEN NEW.context_key='[1921,1080,0,0,1]' "
            "BEGIN SELECT RAISE(ABORT, 'private failure'); END"
        )
    other = SCREEN | {"context_key": "[1921,1080,0,0,1]"}
    response = client.post(
        "/api/settings/screen-calibrations/import", json={"items": [SCREEN, other]},
    )
    assert response.status_code == 500
    assert response.json()["code"] == "database_error"
    assert client.get("/api/settings/screen-calibrations").json() == []
    assert client.put("/api/settings/screen-calibrations", json=SCREEN).status_code == 200
    assert client.put("/api/settings/acquisition-box", json=BOX).status_code == 200
    with sqlite3.connect(config.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM users WHERE id=1")
        assert db.execute("SELECT updated_by FROM screen_calibrations").fetchone() == (None,)
        assert db.execute("SELECT updated_by FROM acquisition_box_settings").fetchone() == (None,)


MONTAGE = {
    "name": "  常规脑电  ",
    "channel_count": 8,
    "reference_mode": "ears",
    "custom_reference": None,
    "electrodes": ["CPz", "Cz", "Fz", "AFz", "C3", "C4", "CP3", "CP4"],
    "version": 0,
}
MONTAGE_PATH = "/api/settings/montages"
MONTAGE_ID = "6f30cc41-6506-42ad-8186-96f3081f3400"


def test_montage_persists_and_rejects_stale_edits(config, client):
    url = f"{MONTAGE_PATH}/{MONTAGE_ID}"
    assert client.get(MONTAGE_PATH).json() == []
    response = client.put(url, json=MONTAGE)
    assert response.status_code == 200, response.text
    first = response.json()
    assert first == MONTAGE | {"id": MONTAGE_ID, "name": "常规脑电", "version": 1}
    assert client.put(url, json=MONTAGE).json() == first

    change = MONTAGE | {
        "reference_mode": "custom",
        "custom_reference": " Cz ",
        "version": 1,
        "electrodes": ["Cz", "CPz", *MONTAGE["electrodes"][2:]],
    }
    saved = client.put(url, json=change).json()
    assert saved == change | {
        "id": MONTAGE_ID,
        "name": "常规脑电",
        "custom_reference": "Cz",
        "version": 2,
    }
    assert client.put(url, json=change | {"name": "过期草稿"}).status_code == 409
    with TestClient(create_app(config), headers=HEADERS) as other:
        assert other.get(MONTAGE_PATH).status_code == 401
        assert other.put(url, json=MONTAGE).status_code == 401
        other.post("/api/auth/login", json={"username": "other", "password": "Demo123456"})
        assert other.get(MONTAGE_PATH).json() == [saved]


def test_fixed_product_preserves_other_montages_without_allowing_edits(config, client, monkeypatch):
    url = f"{MONTAGE_PATH}/{MONTAGE_ID}"
    assert client.put(url, json=MONTAGE).status_code == 200
    monkeypatch.setenv("EEG_PRODUCT_SPEC", "NS-M1601")
    with TestClient(create_app(config), headers=HEADERS) as fixed:
        fixed.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        assert fixed.put(url, json=MONTAGE | {"name": "更改", "version": 1}).status_code == 409
        assert fixed.delete(url, params={"version": 1}).status_code == 409
        assert fixed.get(MONTAGE_PATH).json() == [MONTAGE | {
            "id": MONTAGE_ID, "name": "常规脑电", "version": 1,
        }]


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": " "},
        {"channel_count": 9},
        {"channel_count": 16},
        {"electrodes": ["A1", *MONTAGE["electrodes"][1:]]},
        {"electrodes": ["Cz", *MONTAGE["electrodes"][1:]]},
        {"electrodes": ["未知电极", *MONTAGE["electrodes"][1:]]},
        {"reference_mode": "custom", "custom_reference": " "},
        {"reference_mode": "average", "custom_reference": "Cz"},
    ],
)
def test_montage_invalid_data_does_not_create_scheme(client, overrides):
    assert client.put(f"{MONTAGE_PATH}/{MONTAGE_ID}", json=MONTAGE | overrides).status_code == 422
    assert client.get(MONTAGE_PATH).json() == []


def test_legacy_montage_labels_keep_the_saved_channel_order(config, client):
    legacy = MONTAGE | {
        "channel_count": 32,
        "electrodes": (
            "CPZ Cz Fz AFz C3 C4 CP3 CP4 FC3 FC4 FPZ FCz T7 T8 Pz Oz "
            "FP1 fp2 F3 F4 F7 fc7 F8 FC8 TP7 TP8 P3 P4 O1 O2 P7 P8"
        ).split(),
    }
    expected = (
        "CPz Cz Fz AFz C3 C4 CP3 CP4 FC3 FC4 Fpz FCz T7 T8 Pz Oz "
        "Fp1 Fp2 F3 F4 F7 FT7 F8 FT8 TP7 TP8 P3 P4 O1 O2 P7 P8"
    ).split()
    url = f"{MONTAGE_PATH}/{MONTAGE_ID}"
    assert client.put(url, json=legacy).status_code == 200
    with sqlite3.connect(config.database_path) as db:
        assert json.loads(db.execute(
            "SELECT electrodes FROM montage_schemes WHERE id = ?", (MONTAGE_ID,),
        ).fetchone()[0]) == expected
        db.execute("UPDATE montage_schemes SET electrodes = ? WHERE id = ?", (
            json.dumps(legacy["electrodes"]), MONTAGE_ID,
        ))

    [saved] = client.get(MONTAGE_PATH).json()
    assert saved["electrodes"] == expected
    assert client.put(url, json=legacy).json() == saved
    duplicate = expected.copy()
    duplicate[23] = "FC7"
    assert client.put(url, json=legacy | {"electrodes": duplicate, "version": 1}).status_code == 422


def test_montage_named_schemes_can_coexist_without_overwriting(client):
    first = client.put(f"{MONTAGE_PATH}/{MONTAGE_ID}", json=MONTAGE).json()
    other_id = "76cff0cd-04ea-4f34-84ad-539af71cc41c"
    other_url = f"{MONTAGE_PATH}/{other_id}"
    assert client.put(other_url, json=MONTAGE).status_code == 409
    second = client.put(other_url, json=MONTAGE | {"name": "术后复查"}).json()
    assert {row["id"]: row for row in client.get(MONTAGE_PATH).json()} == {
        MONTAGE_ID: first,
        other_id: second,
    }


def test_montage_accepts_all_electrode_positions_and_deletes_by_version(client):
    url = f"{MONTAGE_PATH}/{MONTAGE_ID}"
    draft = MONTAGE | {"electrodes": ["Fp1", *MONTAGE["electrodes"][1:]]}
    response = client.put(url, json=draft)
    assert response.status_code == 200, response.text
    assert response.json()["electrodes"] == draft["electrodes"]
    assert client.put(url, json=draft | {"version": 1, "name": "八导复查"}).status_code == 200
    assert client.delete(url, params={"version": 1}).status_code == 409
    assert client.delete(f"{MONTAGE_PATH}/default", params={"version": 1}).status_code == 422
    assert client.delete(url, params={"version": 2}).status_code == 204
    assert client.delete(url, params={"version": 2}).status_code == 204
    assert client.get(MONTAGE_PATH).json() == []
