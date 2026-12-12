import sqlite3
import struct
import time
from binascii import crc32
from ipaddress import IPv4Address
from threading import Event

import pytest
from fastapi.testclient import TestClient

from eeg_backend.application.auth import create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.domain.acquisition_box import Candidate
from eeg_backend.infrastructure.devices import ab32, ab32_firmware, ab32_usb
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

FIRMWARE = "/api/admin/acquisition-box-firmware"


def wait_for_firmware_job(client, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"{FIRMWARE}/job")
        assert response.status_code == 200, response.text
        state = response.json()
        assert state["id"] == job_id
        if state["phase"] in {"success", "failed", "uncertain"}:
            return state
        time.sleep(0.025)
    pytest.fail(f"Firmware job {job_id} did not finish")


def ota_entry(sequence, state):
    return (
        struct.pack("<I20xII", sequence, state, crc32(struct.pack("<I", sequence), 0xffffffff))
        + b"\xff" * (4096 - 32)
    )


def test_pending_update_is_written_to_other_sector_and_app():
    before = ota_entry(19, 2) + ota_entry(20, 2)
    current = ab32_usb.boot_choice(before)
    assert (current.slot, current.sector) == (1, 1)
    sector, entry = ab32_usb.next_boot(current)
    assert sector == 0
    assert struct.unpack_from("<I20xII", entry)[:2] == (21, 0)
    assert ab32_usb.boot_choice(entry + before[4096:]).slot == 0


def test_failed_boot_cannot_override_previous_valid_slot():
    assert ab32_usb.boot_choice(ota_entry(21, 4) + ota_entry(20, 2)).slot == 1


def test_arbitrary_payload_is_not_a_firmware_image():
    with pytest.raises(ab32_firmware.FirmwareError):
        ab32_firmware.parse_image(b"random data")


def test_same_semantic_version_with_different_build_is_not_success():
    target = ab32_firmware.Version("v1.0.0", "Nov 17 2026 11:23:58")
    current = ab32_firmware.Version("v1.0.0", "Nov 11 2026 10:27:42")
    assert not ab32_firmware.confirmed_wifi_boot(
        (current, "AABBCCDD"), (current, "AA112233"), target,
    )
    assert not ab32_firmware.confirmed_wifi_boot(
        (current, "AABBCCDD"), (target, "AABBCCDD"), target,
    )
    assert ab32_firmware.confirmed_wifi_boot(
        (current, "AABBCCDD"), (target, "AA112233"), target,
    )
    assert not ab32_firmware.confirmed_wifi_boot(
        (target, "AABBCCDD"), (target, "AA112233"), target, acknowledged=False,
    )


def test_usb_write_verification_failure_keeps_original_boot_selector(monkeypatch):
    from contextlib import contextmanager

    from esptool.util import FatalError

    target = ab32_usb.UsbTarget("COM7", "ABCDEF123456")
    version = ab32_firmware.Version("v1.0.0", "build")
    image = ab32_firmware.Image(b"new application", version, 0, 999)
    current = ab32_usb.BootChoice(slot=1, sector=1, sequence=20, state=2)
    writes = []

    @contextmanager
    def connected(_target):
        yield object(), "ABCDEF123456", 100

    def failed_readback(_esp, _image):
        raise FatalError("digest mismatch")

    monkeypatch.setattr(ab32_usb, "_connected", connected)
    monkeypatch.setattr(ab32_usb, "_inspect", lambda _: (current, image))
    monkeypatch.setattr(
        ab32_usb.cmds, "write_flash", lambda _, updates, **kw: writes.extend(updates),
    )
    monkeypatch.setattr(ab32_usb.cmds, "verify_flash", failed_readback)
    with pytest.raises(ab32_firmware.FirmwareError) as error:
        ab32_usb.upgrade_usb(target, image, lambda *_: None)
    assert not error.value.uncertain
    assert writes == [(0x10000, b"new application")]


def test_wifi_sends_one_multipart_firmware_http_request(monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from ipaddress import IPv4Address

    received = []

    class Device(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler dispatch name
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, self.headers["Content-Type"], payload))
            self.send_response(200)
            self.end_headers()

    peer = IPv4Address("127.0.0.1")
    payload = b"\x00hello\xff\r\n\x00world"
    target = ab32_firmware.WifiTarget(peer, "AB_EEG_9F817360", "uuid:fixture")
    with HTTPServer(("127.0.0.1", 0), Device) as server:
        monkeypatch.setattr(ab32_firmware.ab32, "CONTROL_PORT", server.server_port)
        monkeypatch.setattr(ab32_firmware.ab32, "direct_source", lambda _: peer)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            ab32_firmware._upload(target, "AABBCCDD", payload, lambda *_: None)
        finally:
            server.shutdown()
            thread.join()

    [(path, content_type, body)] = received
    assert path == "/update?token=AABBCCDD"
    assert content_type.startswith("multipart/form-data; boundary=")
    boundary = content_type.split("boundary=")[1].encode()
    assert b'name="firmware"; filename="firmware.bin"' in body
    assert body.split(b"\r\n\r\n", 1)[1] == payload + b"\r\n--" + boundary + b"--\r\n"


def test_non_administrators_cannot_enumerate_or_upgrade_devices(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "doctor", "Test123456")

    def unexpected_device_access():
        pytest.fail("Unauthorized request accessed the USB device")

    monkeypatch.setattr(ab32_usb, "find_target", unexpected_device_access)
    base = FIRMWARE
    with TestClient(create_app(settings), headers={"X-EEG-Client": "desktop"}) as client:
        assert client.get(f"{base}/targets/wifi").status_code == 401
        assert client.get(f"{base}/target/usb").status_code == 401
        assert client.post(
            "/api/auth/login", json={"username": "doctor", "password": "Test123456"},
        ).status_code == 200
        assert client.get(f"{base}/targets/wifi").status_code == 403
        assert client.get(f"{base}/target/usb").status_code == 403
        assert client.post(f"{base}/jobs/usb?target=COM7").status_code == 403


def test_wifi_firmware_targets_follow_verified_pairing_history(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    first = Candidate(
        name="AB-32", serial_number="AB_EEG_1234ABCD",
        udn="uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        ip_address=IPv4Address("192.168.1.10"),
    )
    second = first.model_copy(update={
        "serial_number": "AB_EEG_12345678",
        "udn": "uuid:aaaaaaaa-bbbb-cccc-dddd-ffffffffffff",
        "ip_address": IPv4Address("192.168.1.11"),
    })
    version = ab32_firmware.Version("v1.0.0", "Nov 17 2026 11:23:58")
    read_targets = []
    write_targets = []

    def read_version(target):
        read_targets.append(target.serial)
        return version

    def upgrade(target, _image, _progress):
        write_targets.append(target.serial)
        return version

    monkeypatch.setattr(ab32, "discover", lambda ip, **_: [
        device for device in (first, second) if device.ip_address == ip
    ])
    monkeypatch.setattr(ab32, "battery", lambda *_args, **_kwargs: 50)
    monkeypatch.setattr(ab32_firmware, "read_wifi_version", read_version)
    monkeypatch.setattr(ab32_firmware, "parse_image", lambda data: ab32_firmware.Image(
        data, version, 0, 999,
    ))
    monkeypatch.setattr(ab32_firmware, "upgrade_wifi", upgrade)
    base = FIRMWARE
    pairing = "/api/settings/acquisition-box/pairing"

    with TestClient(create_app(settings), headers={"X-EEG-Client": "desktop"}) as client:
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "admin",
        }).is_success
        assert client.post("/api/auth/change-password", json={
            "current_password": "admin", "new_password": "TestAdmin123",
        }).status_code == 204
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "TestAdmin123",
        }).is_success

        def pair(device, previous_id=None):
            fields = device.model_dump(
                mode="json", include={"ip_address", "connection_port", "serial_number", "udn"},
            )
            result = client.post(pairing, json={**fields, "expected_paired_device_id": previous_id})
            assert result.status_code == 200, result.text
            return result.json()["device"]["id"]

        def targets():
            result = client.get(f"{base}/targets/wifi")
            assert result.status_code == 200
            return [device["id"] for device in result.json()]

        def submit(device):
            return client.post(
                f"{base}/jobs/wifi", params={"target": device.serial_number},
                content=b"test firmware", headers={"Content-Type": "application/octet-stream"},
            )

        def read(device):
            return client.get(f"{base}/target/wifi", params={"target": device.serial_number})

        assert targets() == []
        assert read(first).status_code == 409
        first_id = pair(first)
        assert targets() == [first.serial_number]
        second_id = pair(second, first_id)
        assert targets() == [second.serial_number, first.serial_number]
        assert client.get(f"{base}/target/wifi").json()["id"] == second.serial_number
        assert read(first).json()["id"] == first.serial_number
        assert read_targets == [second.serial_number, first.serial_number]

        stale_unpair = client.delete(pairing, params={"expected_paired_device_id": first_id})
        assert stale_unpair.status_code == 409
        assert targets() == [second.serial_number, first.serial_number]
        unpaired = client.delete(pairing, params={"expected_paired_device_id": second_id})
        assert unpaired.status_code == 200, unpaired.text
        assert unpaired.json()["paired_device_id"] is None
        assert targets() == [first.serial_number]
        assert client.get(f"{base}/target/wifi").json() is None
        assert read(second).status_code == 409
        assert submit(second).status_code == 409
        assert read_targets == [second.serial_number, first.serial_number]
        assert write_targets == []
        submitted = submit(first)
        assert submitted.status_code == 202, submitted.text
        finished = wait_for_firmware_job(client, submitted.json()["id"])
        assert finished["phase"] == "success", finished
        assert finished["target"] == first.serial_number
        assert finished["progress"] == 100
        assert write_targets == [first.serial_number]
        assert pair(second) == second_id
        assert targets() == [second.serial_number, first.serial_number]

        with sqlite3.connect(settings.database_path) as db:
            db.execute("UPDATE devices SET disabled_at=1 WHERE id=?", (first_id,))
        assert targets() == [second.serial_number]
        assert read(first).status_code == 409
        assert submit(first).status_code == 409


def test_firmware_pairing_migration_preserves_the_current_verified_device(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0025_bandpass_order")
    with sqlite3.connect(settings.database_path) as db:
        db.executemany(
            "INSERT INTO devices (id, name, device_type, channel_count, default_sample_rate, "
            "created_at, updated_at, serial_number, ab32_udn, ip_address, connection_port) "
            "VALUES (?, 'AB-32', 'AB-32', 32, 1000, 1, 1, ?, ?, ?, 80)",
            [
                (1, "AB_EEG_12345678", "uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "192.168.1.10"),
                (2, "AB_EEG_1234ABCD", "uuid:aaaaaaaa-bbbb-cccc-dddd-ffffffffffff", "192.168.1.11"),
            ],
        )
        db.execute("UPDATE acquisition_box_settings SET paired_device_id=1, paired_at=1 WHERE id=1")
    initialize_database(settings)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT id, firmware_pairing_allowed FROM devices ORDER BY id"
        ).fetchall() == [(1, 1), (2, 0)]
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_usb_job_blocks_parallel_operations_and_reports_checked_version(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    initialize_accounts(settings)
    release = Event()

    def read_device(_target):
        assert release.wait(5)
        return ab32_firmware.Version("v1.0.0", "Nov 17 2026 11:23:58")

    serial = "ABCDEF123456"
    monkeypatch.setattr(ab32_usb, "find_target", lambda: ab32_usb.UsbTarget("COM7", serial))
    monkeypatch.setattr(ab32_usb, "read_usb_version", read_device)
    base = FIRMWARE
    login = "/api/auth/login"
    with TestClient(create_app(settings), headers={"X-EEG-Client": "desktop"}) as client:
        try:
            assert client.post(login, json={"username": "admin", "password": "admin"}).is_success
            assert client.post("/api/auth/change-password", json={
                "current_password": "admin", "new_password": "TestAdmin123",
            }).status_code == 204
            assert client.post(login, json={
                "username": "admin", "password": "TestAdmin123",
            }).status_code == 200
            response = client.post(f"{base}/version/usb?target={serial}")
            assert response.status_code == 202
            assert response.json()["phase"] == "checking"
            assert client.post(f"{base}/version/usb?target={serial}").status_code == 409
            assert client.get("/api/acquisition/sessions/exit-status").json() == {
                "active": True, "firmware": True,
            }
        finally:
            release.set()
        result = wait_for_firmware_job(client, response.json()["id"])
        assert result["phase"] == "success"
        assert result["version"] == {"version": "v1.0.0", "build_time": "Nov 17 2026 11:23:58"}
