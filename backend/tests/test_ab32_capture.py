"""AB-32 protocol tests on loopback; no network traffic reaches physical equipment."""

import json
import socket
import struct
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from threading import Thread
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_acquisition_sessions import prepare_ready, stop_and_wait
from test_acquisition_sessions import setup as setup

from eeg_backend.acquisition.recording import recover_recording
from eeg_backend.acquisition.worker import worker_main
from eeg_backend.application.playback import playback_metadata, playback_window
from eeg_backend.domain.acquisition import AcquisitionError, PrepareSessionInput
from eeg_backend.domain.exports import ExportLimits, ExportSource
from eeg_backend.exports.writer import convert_record
from eeg_backend.infrastructure.devices import ab32
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionBoxSettings,
    Device,
    Examination,
)

SERIAL = "AB_EEG_01234567"
UDN = "uuid:00000000-1111-2222-3333-444444444444"
HOST = "127.0.0.1"


@pytest.fixture
def protocol():
    from eeg_backend.infrastructure.devices import ab32_capture

    return ab32_capture


class Box:
    def __init__(self, handler):
        self.http = ThreadingHTTPServer((HOST, 0), handler)
        self.http.box = self
        self.http_thread = Thread(target=self.http.serve_forever, args=(0.01,), daemon=True)
        self.http_thread.start()
        with closing(socket.socket()) as sock:
            sock.bind((HOST, 0))
            self.port = sock.getsockname()[1]
        self.calls = []
        self.config = {
            "device_ip": HOST, "serial_number": SERIAL, "udn": UDN,
            "sample_rate_hz": 500, "gain": 12, "channel_count": 16,
        }
        self.serial = SERIAL
        self.tcp = {
            "connected": 0, "ip_address": "", "port": 0, "latency": 10,
            "output": "raw", "delimiter": False,
        }
        self.rate = 500
        self.gains = [12] * 32
        self.peer = None
        self.lose_post_response = False
        self.lose_delete_response = False
        self.lose_description_response = False
        self.acknowledge_mode = True

    def respond(self, method, path, data):
        self.calls.append((method, path, data))
        match method, path:
            case "GET", "/description.xml":
                if self.lose_description_response:
                    self.lose_description_response = False
                    return None
                return f"""
                    <root xmlns="urn:schemas-upnp-org:device-1-0">
                      <device>
                        <deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>
                        <modelName>AB-32</modelName><manufacturer>YanShiTech</manufacturer>
                        <serialNumber>{self.serial}</serialNumber><UDN>{UDN}</UDN>
                      </device>
                    </root>
                """.strip().encode()
            case "GET", "/tcp":
                return self.tcp
            case "GET", "/stream/stop":
                return b"Stream stopped"
            case "GET", "/excitation?on=0":
                return {"excitation": "off"}
            case "GET", "/all":
                return {
                    "name": "AB-32", "board_connected": True, "num_channels": 32,
                    "sample_rate": self.rate, "gains": self.gains, "ota_token": "ABCDEF12",
                }
            case "POST", "/command":
                mode = {"M0": 8, "M1": 16, "M2": 32}.get(data["command"])
                if mode is not None and self.acknowledge_mode:
                    return f"Mode set to {mode} channels$$$".encode("ascii")
                return b""
            case "POST", "/tcp":
                self.peer = socket.create_connection((data["ip"], data["port"]), timeout=1)
                self.tcp.update(connected=1, ip_address=data["ip"], port=data["port"])
                return self.tcp if not self.lose_post_response else None
            case "GET", "/stream/start":
                return b"Stream started"
            case "DELETE", "/tcp":
                self.peer.close()
                self.peer = None
                self.tcp.update(connected=0, ip_address="", port=0)
                return None if self.lose_delete_response else b"TCP disconnected"
        raise AssertionError(f"Unexpected AB-32 request: {method} {path}")

    def close(self):
        if self.peer is not None:
            self.peer.close()
        self.http.shutdown()
        self.http_thread.join()
        self.http.server_close()


@pytest.fixture
def box(monkeypatch, protocol):
    class Handler(BaseHTTPRequestHandler):
        def handle_call(self):
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            body = self.server.box.respond(
                self.command, self.path, json.loads(data) if data else None,
            )
            if body is not None:
                if isinstance(body, dict):
                    body = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        do_GET = do_POST = do_DELETE = handle_call

        def log_message(self, *_):
            pass

    fixture = Box(Handler)
    monkeypatch.setattr(ab32, "CONTROL_PORT", fixture.http.server_port)
    monkeypatch.setattr(ab32, "direct_source", lambda _: IPv4Address(HOST))
    monkeypatch.setattr(protocol, "DATA_PORT", fixture.port)
    try:
        yield fixture
    finally:
        fixture.close()


def test_paused_input_types_reuse_channel_command_and_restore_on_release(box, protocol):
    box.config["channel_count"] = 32
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        adapter.start()
        with pytest.raises(protocol.AB32CaptureError, match="完全暂停"):
            adapter.set_input_types({0: "test"})
        adapter.stop()
        while adapter.read_batch():
            pass
        adapter.set_input_types({0: "test", 3: "test", 25: "test", 31: "test"})
        assert box.calls[-1] == ("POST", "/command", {
            "command": "x1055101Xx4055101XxX055101XxL055101X",
        })
        adapter.set_input_types({0: "normal", 1: "test"})
        assert box.calls[-2:] == [
            ("POST", "/command", {"command": "x1050101X"}),
            ("POST", "/command", {"command": "x2055101X"}),
        ]
        adapter.resume()
        assert box.calls[-1] == ("GET", "/stream/start", None)
    finally:
        adapter.release()
    commands = [data["command"] for method, path, data in box.calls if path == "/command"]
    assert "".join(commands[-4:]) == "".join(f"x{ch}050101X" for ch in protocol.SELECTORS)


def test_prepare_programs_only_active_channels_and_starts_on_request(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    descriptor = adapter.prepare(box.config)
    try:
        assert descriptor.source_type == "ab32_test"
        assert descriptor.timestamp_source == "host_receive"
        assert descriptor.sample_rate_hz == 500
        assert len(descriptor.channels) == 16
        assert descriptor.device_identity["serial_number"] == SERIAL
        assert descriptor.device_identity["ip_address"] == HOST
        assert "ABCDEF12" not in descriptor.model_dump_json()
        assert box.calls == [
            ("GET", "/description.xml", None),
            ("GET", "/tcp", None),
            ("GET", "/stream/stop", None),
            ("GET", "/excitation?on=0", None),
            ("POST", "/command", {"command": "~5"}),
            ("POST", "/command", {"command": "M1"}),
            ("POST", "/command", {"command": (
                "x1050101Xx2050101Xx3050101Xx4050101X"
                "x5050101Xx6050101Xx7050101Xx8050101X"
            )}),
            ("POST", "/command", {"command": (
                "xQ050101XxW050101XxE050101XxR050101X"
                "xT050101XxY050101XxU050101XxI050101X"
            )}),
            ("GET", "/all", None),
            ("GET", "/tcp", None),
            ("POST", "/tcp", {"ip": HOST, "port": box.port, "latency": 10}),
        ]
        adapter.start()
        assert box.calls[-1] == ("GET", "/stream/start", None)
    finally:
        adapter.release()
    assert any(call[0:2] == ("DELETE", "/tcp") for call in box.calls)
    assert [call[2]["command"] for call in box.calls[-2:]] == [
        "x1050101Xx2050101Xx3050101Xx4050101Xx5050101Xx6050101Xx7050101Xx8050101X",
        "xQ050101XxW050101XxE050101XxR050101XxT050101XxY050101XxU050101XxI050101X",
    ]


def test_requested_gain_keeps_device_at_default_twelve_gain(box, protocol):
    box.config["gain"] = 6
    adapter = protocol.AB32CaptureAdapter("test")
    descriptor = adapter.prepare(box.config)
    try:
        assert descriptor.sample_rate_hz == 500
        gain_commands = [data["command"] for method, path, data in box.calls if path == "/command"]
        device_gain_command = next(command for command in gain_commands if command.startswith("x"))
        assert device_gain_command.startswith("x1050101X")
        assert box.calls[-3] == ("GET", "/all", None)
    finally:
        adapter.release()


def test_resume_starts_same_owned_connection_after_drain(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    peer = box.peer
    try:
        adapter.start()
        peer.sendall(sample(253, 100))
        adapter.stop()
        before = adapter.read_batch()
        assert before.first_sample_index == 0
        assert adapter.read_batch() is None
        adapter.resume()
        assert box.peer is peer
        assert box.calls[-1] == ("GET", "/stream/start", None)
        peer.sendall(sample(9, 200))
        adapter.stop()
        after = adapter.read_batch()
        assert after.first_sample_index == before.sample_count
        assert after.batch_sequence == before.batch_sequence + 1
        assert after.gaps == []
        assert adapter.read_batch() is None
        adapter.resume()
        assert box.peer is peer
    finally:
        adapter.release()


@pytest.mark.parametrize(
    "change,reason", [("identity", "identity_changed"), ("busy", "device_busy")],
)
def test_prepare_does_not_touch_stale_or_owned_device(box, protocol, change, reason):
    if change == "identity":
        box.serial = "AB_EEG_FEDCBA98"
    else:
        box.tcp.update(connected=1, ip_address="192.168.1.50", port=7000)
    adapter = protocol.AB32CaptureAdapter("test")
    with pytest.raises(protocol.AB32CaptureError) as failure:
        adapter.prepare(box.config)
    assert failure.value.reason == reason
    assert all(
        method == "GET" and path in {"/description.xml", "/tcp"} for method, path, _ in box.calls
    )


def test_invalid_route_opens_no_device_socket(box, protocol, monkeypatch):
    monkeypatch.undo()
    with pytest.raises(protocol.AB32CaptureError):
        protocol.AB32CaptureAdapter("test").prepare(box.config)
    assert box.calls == []


def test_bad_readback_never_connects_and_restores_test_channels(box, protocol):
    box.rate = 250
    box.config["channel_count"] = 8
    with pytest.raises(protocol.AB32CaptureError) as failure:
        protocol.AB32CaptureAdapter("test").prepare(box.config)
    assert failure.value.reason == "configuration_failed"
    assert "ABCDEF12" not in str(failure.value)
    assert all((method, path) != ("POST", "/tcp") for method, path, _ in box.calls)
    assert box.calls[-1][2]["command"].startswith("x1050101X")


def test_missing_channel_mode_acknowledgement_does_not_program_test_inputs(box, protocol):
    box.acknowledge_mode = False
    with pytest.raises(protocol.AB32CaptureError) as failure:
        protocol.AB32CaptureAdapter("test").prepare(box.config)
    assert failure.value.reason == "configuration_failed"
    assert box.calls[-1] == ("POST", "/command", {"command": "M1"})


@pytest.mark.parametrize("rate,rate_command", [(250, "~6"), (1000, "~4")])
def test_supported_alternate_sample_rates_use_firmware_codes(box, protocol, rate, rate_command):
    box.rate = rate
    box.config.update(sample_rate_hz=rate, channel_count=8)
    adapter = protocol.AB32CaptureAdapter("test")
    descriptor = adapter.prepare(box.config)
    try:
        assert descriptor.sample_rate_hz == rate
        assert ("POST", "/command", {"command": rate_command}) in box.calls
        assert ("POST", "/command", {"command": "M0"}) in box.calls
    finally:
        adapter.release()


def test_cancel_between_configuration_and_callback_rolls_back(box, protocol):
    box.config["cancel_requested"] = lambda: any(call[1] == "/all" for call in box.calls)
    with pytest.raises(protocol.AB32CaptureError) as failure:
        protocol.AB32CaptureAdapter("test").prepare(box.config)
    assert failure.value.reason == "cancelled"
    assert all((method, path) != ("POST", "/tcp") for method, path, _ in box.calls)
    assert box.calls[-1][2]["command"].startswith("xQ050101X")


def test_ambiguous_post_does_not_retry_and_disconnects_confirmed_callback(box, protocol):
    box.lose_post_response = True
    with pytest.raises(protocol.AB32CaptureError):
        protocol.AB32CaptureAdapter("test").prepare(box.config)
    operations = [call[:2] for call in box.calls]
    assert operations.count(("POST", "/tcp")) == 1
    assert operations.count(("DELETE", "/tcp")) == 1
    assert box.peer is None


def test_stop_rechecks_identity_after_one_lost_description_response(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        adapter.start()
        before = len(box.calls)
        box.lose_description_response = True
        adapter.stop()
        assert [request[:2] for request in box.calls[before:]] == [
            ("GET", "/description.xml"), ("GET", "/description.xml"),
            ("GET", "/tcp"), ("GET", "/stream/stop"),
        ]
        assert adapter.read_batch() is None
        adapter.resume()
    finally:
        adapter.release()


def test_stop_does_not_send_command_when_retried_description_shows_another_box(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        adapter.start()
        before = len(box.calls)
        box.lose_description_response = True
        box.serial = "AB_EEG_01234568"
        with pytest.raises(protocol.AB32CaptureError) as failure:
            adapter.stop()
        assert failure.value.reason == "identity_changed"
        assert [request[:2] for request in box.calls[before:]] == [
            ("GET", "/description.xml"), ("GET", "/description.xml"),
        ]
    finally:
        box.serial = SERIAL
        adapter.release()


def test_cleanup_does_not_mutate_connection_now_owned_by_another_host(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    adapter.start()
    before = len(box.calls)
    box.tcp.update(ip_address="192.168.1.50")
    with pytest.raises(protocol.AB32CaptureError) as failure:
        adapter.release()
    assert failure.value.reason == "cleanup_failed"
    assert all(
        method == "GET" and path in {"/description.xml", "/tcp"}
        for method, path, _ in box.calls[before:]
    )
    assert box.peer.recv(1) == b""  # Local socket is closed even though ownership changed.
    adapter.release()


def test_cleanup_does_not_delete_when_old_socket_is_closed_but_tuple_is_reused(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    before = len(box.calls)
    box.peer.shutdown(socket.SHUT_WR)
    with pytest.raises(protocol.AB32CaptureError) as failure:
        adapter.release()
    assert failure.value.reason == "cleanup_failed"
    assert [call[:2] for call in box.calls[before:]] == [
        ("GET", "/description.xml"), ("GET", "/tcp"),
    ]


def test_uncertain_delete_uses_idle_readback_before_restoring_input(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    box.lose_delete_response = True
    adapter.release()
    assert [call[:2] for call in box.calls].count(("DELETE", "/tcp")) == 1
    assert box.calls[-1][2]["command"].startswith("xQ050101X")


def frame(sequence, values, *, footer=0xC0):
    return (
        bytes([0xA0, sequence])
        + b"".join(value.to_bytes(3, "big", signed=True) for value in values)
        + b"\x00" * 6
        + bytes([footer])
    )


def sample(sequence, base):
    return b"".join(
        frame(sequence, [base + index for index in range(group, group + 8)])
        for group in range(0, 32, 8)
    )


def loopback_worker(config, commands, events, preview, http_port, data_port):
    from eeg_backend.infrastructure.devices import ab32_capture

    ab32.CONTROL_PORT = http_port
    ab32.direct_source = lambda _: IPv4Address(HOST)
    ab32_capture.DATA_PORT = data_port
    worker_main(config, commands, events, preview)


def test_hardware_session_freezes_settings_and_saves_ab32_record(setup, box):
    manager, original, engine, settings = setup
    with Session(engine) as db:
        now = int(time.time())
        device = Device(
            name=SERIAL, device_type="AB-32", serial_number=SERIAL, ab32_udn=UDN,
            ip_address=HOST, connection_port=80, channel_count=32, default_sample_rate=500,
            created_at=now, updated_at=now,
        )
        db.add(device)
        db.flush()
        pairing = db.get(AcquisitionBoxSettings, 1)
        pairing.paired_device_id = device.id
        pairing.paired_at = now
        db.commit()

    def worker_factory(*, target, args):
        assert target is worker_main
        return manager.ctx.Process(
            target=loopback_worker, args=(*args, box.http.server_port, box.port),
        )

    manager.worker_factory = worker_factory
    request = PrepareSessionInput(
        request_key=str(uuid4()), patient_id=original.patient_id, source_type="ab32_test",
        channel_count=16, sample_rate_hz=500, gain=12, reference="custom",
        custom_reference="Pz", duration_minutes=3,
        preview_filters={"notch": "power50"},
    )
    cancelled = manager.prepare(1, request)
    assert cancelled.state == "preparing"
    assert manager.stop(1, cancelled.id).state == "stopping"
    assert manager._wait(1, cancelled.id, {"cancelled"}).source_type == "ab32_test"
    assert ("GET", "/stream/start", None) not in box.calls

    request = request.model_copy(update={"request_key": str(uuid4())})
    prepared = manager.prepare(1, request)
    assert prepared.state == "preparing"
    assert prepared.source_type == "ab32_test"
    assert manager.prepare(1, request).id == prepared.id
    with pytest.raises(AcquisitionError, match="其他检查配置"):
        manager.prepare(1, request.model_copy(update={"sample_rate_hz": 250}))
    ready = manager._wait(1, prepared.id, {"ready"})
    assert ready.descriptor.sample_rate_hz == 500
    assert ready.snapshot["custom_reference"] == "Pz"
    assert ready.snapshot["duration_minutes"] == 3
    started = manager.start(1, ready.id)
    assert started.state == "recording"
    assert started.examination_code.startswith("EX-")
    assert started.examination_code.endswith("-0001")
    box.peer.sendall(sample(10, 150) + sample(12, 200) + sample(13, 250) + sample(14, 300))
    preview = ()  # Wait for the filtered snapshot before stopping and draining the tail.
    deadline = time.monotonic() + 3
    while not preview and time.monotonic() < deadline:
        time.sleep(0.025)
        preview = manager.previews_after(ready.id, None)
    assert preview and preview[0]["gap_samples"] == [1]
    assert manager.stop(1, ready.id).state == "stopping"
    completed = manager._wait(1, ready.id, {"completed"})
    assert completed.sample_count == 4
    assert completed.error is None

    with Session(engine) as db:
        record = db.scalar(
            select(Examination).where(Examination.acquisition_session_id == ready.id)
        )
        assert record.source_type == "ab32_test"
        assert record.eeg_number == started.examination_code
        assert record.examination_uid == started.examination_uid
        assert (record.channel_count, record.sample_rate) == (16, 500)
        metadata = playback_metadata(db, settings, 1, original.patient_id, record.id)
        assert metadata["eeg_number"] == started.examination_code
        assert metadata["missing_sample_count"] == 1
        window = playback_window(db, settings, 1, original.patient_id, record.id, 0, 4)
        assert len(window["eeg"]) == 16
        assert window["break_samples"] == [1]
        tail = playback_window(db, settings, 1, original.patient_id, record.id, 2, 2)
        assert "break_samples" not in tail
        source = ExportSource(
            record_id=record.id, eeg_number=record.eeg_number,
            patient_id=original.patient_id, session_id=ready.id,
            recording_dir=settings.data_dir / "records" / ready.id, source_type="ab32_test",
        )
    result = recover_recording(source.recording_dir)
    assert result.summary.source_type == "ab32_test"
    raw = struct.unpack("<64d", (source.recording_dir / "samples.bin").read_bytes())
    assert raw[::16] == pytest.approx(
        [value * 4_500_000 / (2**23 - 1) / 12 for value in (150, 200, 250, 300)]
    )
    exported = convert_record(
        source, "edf", settings.data_dir / "test.edf", limits=ExportLimits(),
        report=lambda *args: None, cancelled=lambda: False,
    )
    import pyedflib

    with pyedflib.EdfReader(str(exported.path)) as reader:
        assert reader.getAdmincode() == started.examination_code
        assert "AB32_MISSING_SAMPLES=1" in reader.readAnnotations()[2].tolist()
    commands = [data["command"] for method, path, data in box.calls if path == "/command"]
    assert "0" not in commands
    assert commands[-1].startswith("xQ050101X")
    assert box.peer is None

    next_session = prepare_ready(manager, request.model_copy(update={"request_key": str(uuid4())}))
    next_started = manager.start(1, next_session.id)
    assert next_started.examination_code == started.examination_code[:-4] + "0002"
    box.peer.sendall(sample(15, 350))
    stop_and_wait(manager, next_session.id, "completed")


def test_split_and_corrupt_frames_preserve_channel_order_and_sample_indexes(box, protocol):
    box.config["channel_count"] = 32
    box.config["gain"] = 24
    box.gains = [12] * 32
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        assert any(
            data and data.get("command") == (
                "xZ050101XxX050101XxC050101XxV050101X"
                "xB050101XxN050101XxM050101XxL050101X"
            )
            for _, _, data in box.calls
        )
        adapter.start()
        before = time.time()
        adapter.insert_marker(13.0, before)
        first = sample(253, -100)
        box.peer.sendall(first[:46])
        assert adapter.read_batch() is None
        corrupt = sample(254, 123)
        # The 2nd frame of sample 254 is truncated. Its neighbours must not shift channels.
        box.peer.sendall(
            first[46:] + corrupt[:46] + corrupt[66:] + sample(255, 400) + sample(0, 1200),
        )
        batches = []
        for _ in range(50):
            batch = adapter.read_batch()
            if batch is not None:
                batches.append(batch)
                break
            time.sleep(0.005)
        assert batches
        box.peer.sendall(sample(1, 1500)[:50])
        adapter.stop()
        while (batch := adapter.read_batch()) is not None:
            batches.append(batch)
        scale = 4_500_000 / 8_388_607 / 12
        assert [value for batch in batches for value in batch.eeg[0]] == pytest.approx(
            [-100 * scale, 400 * scale, 1200 * scale],
        )
        assert [value for batch in batches for value in batch.eeg[31]] == pytest.approx(
            [-69 * scale, 431 * scale, 1231 * scale],
        )
        assert [g["sample_index"] for b in batches for g in b.gaps] == [1, 3]
        assert [g["missing_sample_count"] for b in batches for g in b.gaps] == [1, 1]
        markers = [marker for batch in batches for marker in batch.markers]
        assert [(m.value, m.sample_index, m.requested_at) for m in markers] == [(13.0, 0, before)]
        assert all(
            before <= timestamp <= time.time() for b in batches for timestamp in b.timestamps
        )
        position = 0
        for batch in batches:
            assert batch.first_sample_index == position
            position += batch.sample_count
    finally:
        adapter.release()


def test_connection_close_delivers_complete_buffer_then_reports_failure(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        adapter.start()
        box.peer.sendall(sample(67, 30))
        box.peer.shutdown(socket.SHUT_WR)
        deadline = time.monotonic() + 1
        batch = None
        while batch is None and time.monotonic() < deadline:
            batch = adapter.read_batch()
        assert batch is not None
        assert batch.sample_count == 1
        with pytest.raises(protocol.AB32CaptureError) as failure:
            adapter.read_batch()
        assert failure.value.reason == "stream_disconnected"
        box.tcp.update(connected=0, ip_address="", port=0)
    finally:
        adapter.release()


def test_stop_drain_never_returns_empty_on_a_partial_read(box, protocol, monkeypatch):
    monkeypatch.setattr(protocol, "READ_BYTES", 34)
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        adapter.start()
        box.peer.sendall(sample(67, 100) + sample(68, 200))
        adapter.stop()
        scale = 4_500_000 / 8_388_607 / 12
        received = []
        while (batch := adapter.read_batch()) is not None:
            received.extend(batch.eeg[0])
        assert received == pytest.approx([100 * scale, 200 * scale])
    finally:
        adapter.release()


def test_cannot_start_if_data_arrived_before_start_request(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        box.peer.sendall(sample(10, 100))
        with pytest.raises(protocol.AB32CaptureError):
            adapter.start()
        assert ("GET", "/stream/start", None) not in box.calls
    finally:
        adapter.release()


def test_repeated_prepare_does_not_touch_existing_session(box, protocol):
    adapter = protocol.AB32CaptureAdapter("test")
    adapter.prepare(box.config)
    try:
        before = len(box.calls)
        with pytest.raises(protocol.AB32CaptureError):
            adapter.prepare(box.config)
        assert len(box.calls) == before
        adapter.start()
    finally:
        adapter.release()
