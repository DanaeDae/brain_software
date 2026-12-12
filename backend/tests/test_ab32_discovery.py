import time
from concurrent.futures import Future, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address, IPv4Interface
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from eeg_backend.domain.acquisition_box import ReadTiming
from eeg_backend.infrastructure.devices import ab32

DEVICE_IP = IPv4Address("192.168.42.10")
LOCAL = IPv4Interface("192.168.42.2/24")
UDN = "uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
DESCRIPTION = f"""<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
  <deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>
  <friendlyName>AB-32 EEG</friendlyName><manufacturer>YanShiTech</manufacturer>
  <modelName>AB-32</modelName><serialNumber>AB_EEG_1234ABCD</serialNumber>
  <UDN>{UDN}</UDN>
</device></root>""".encode()


def test_valid_ssdp_location_must_match_the_sender():
    def packet(location, target=ab32.SEARCH_TARGET):
        return (
            f"HTTP/1.1 200 OK\r\nLOCATION: {location}\r\nST: {target}\r\n"
            f"USN: {UDN}::{ab32.SEARCH_TARGET}\r\n\r\n"
        ).encode()

    location = "http://192.168.42.10/description.xml"
    assert ab32.ssdp_identity(packet(location), DEVICE_IP) == UDN
    for invalid in [
        "http://127.0.0.1/description.xml",
        "http://192.168.42.10:81/description.xml",
        "http://192.168.42.10/stream/start",
        "http://192.168.42.10/description.xml?x=1",
    ]:
        assert ab32.ssdp_identity(packet(invalid), DEVICE_IP) is None
    assert ab32.ssdp_identity(packet(location, "ssdp:all"), DEVICE_IP) is None


def test_manual_probe_checks_local_subnet_and_device_fields(monkeypatch):
    monkeypatch.setattr(ab32, "local_interfaces", lambda: [LOCAL])
    calls = []

    def response(ip, source, path, deadline, **_options):
        calls.append((ip, source, path))
        return DESCRIPTION

    monkeypatch.setattr(ab32, "read_device", response)
    assert ab32.discover(DEVICE_IP)[0].model_dump(mode="json") == {
        "name": "AB-32 EEG",
        "device_type": "AB-32",
        "serial_number": "AB_EEG_1234ABCD",
        "udn": UDN,
        "ip_address": str(DEVICE_IP),
        "connection_port": 80,
    }
    assert calls == [(DEVICE_IP, LOCAL.ip, "/description.xml")]
    for address in ("127.0.0.1", "192.168.42.2", "192.168.42.255", "192.168.9.10"):
        with pytest.raises(ab32.DeviceNetworkError, match="设备网段"):
            ab32.discover(IPv4Address(address))
    assert len(calls) == 1


@pytest.mark.parametrize("path", [ab32.DESCRIPTION_PATH, ab32.BATTERY_PATH])
def test_direct_reads_retry_transient_timeout_with_shared_deadline(monkeypatch, path):
    monkeypatch.setattr(ab32, "local_interfaces", lambda: [LOCAL])
    attempts = []

    def response(ip, source, requested_path, deadline, *, attempt_timeout):
        assert (ip, source, requested_path) == (DEVICE_IP, LOCAL.ip, path)
        assert attempt_timeout > ab32.PROBE_TIMEOUT
        attempts.append(deadline)
        if len(attempts) == 1:
            raise ab32.DeviceNetworkError("simulated timeout", reason="timeout")
        if path == ab32.BATTERY_PATH:
            return b'{"battery_mv":3711,"battery_pct":62}'
        return DESCRIPTION

    monkeypatch.setattr(ab32, "read_device", response)
    if path == ab32.BATTERY_PATH:
        assert ab32.battery(DEVICE_IP) == 62
    else:
        assert ab32.discover(DEVICE_IP)[0].udn == UDN
    assert len(attempts) == 2 and attempts[0] == attempts[1]


@pytest.mark.parametrize("retry_delay", [1.7, 2.1])
def test_battery_retry_has_time_for_a_slow_response(monkeypatch, retry_delay):
    now = 0.0
    attempts = []
    timing = ReadTiming()
    monkeypatch.setattr(ab32, "local_interfaces", lambda: [LOCAL])
    monkeypatch.setattr(ab32, "time", SimpleNamespace(monotonic=lambda: now))

    def response(peer, source, path, deadline, *, attempt_timeout):
        nonlocal now
        attempts.append(path)
        remaining = min(attempt_timeout, deadline - now)
        delay = 2.1 if len(attempts) == 1 else retry_delay
        if delay >= remaining:
            now += remaining
            phase = "response_body" if len(attempts) == 1 else "response_headers"
            raise ab32.DeviceNetworkError(
                "simulated timeout", reason="timeout", timeout_phase=phase,
            )
        now += delay
        return b'{"battery_mv":3711,"battery_pct":62}'

    monkeypatch.setattr(ab32, "read_device", response)
    if retry_delay == 1.7:
        assert ab32.battery(DEVICE_IP, timing=timing) == 62
        assert now == pytest.approx(3.7)
        assert timing.timeout_phases == ["response_body"]
    else:
        with pytest.raises(ab32.DeviceNetworkError, match="simulated timeout"):
            ab32.battery(DEVICE_IP, timing=timing)
        assert now == pytest.approx(4)
        assert timing.timeout_phases == ["response_body", "response_headers"]
    assert attempts == ["/battery", "/battery"]
    assert timing.retry_count == 1


@pytest.mark.parametrize("interfaces,reason", [
    ([], "off_link"), ([IPv4Interface("192.168.42.3/24")], "route_changed"),
])
def test_direct_retry_checks_device_route_again(monkeypatch, interfaces, reason):
    routes = iter([[LOCAL], interfaces])
    monkeypatch.setattr(ab32, "local_interfaces", lambda: next(routes))
    sources = []

    def timed_out(_, source, *_args, **_options):
        sources.append(source)
        raise ab32.DeviceNetworkError("simulated timeout", reason="timeout")

    monkeypatch.setattr(ab32, "read_device", timed_out)
    with pytest.raises(ab32.DeviceNetworkError) as raised:
        ab32.battery(DEVICE_IP)
    assert raised.value.reason == reason
    assert sources == [LOCAL.ip]


def test_slow_route_selection_records_timeout_before_opening_a_socket(monkeypatch):
    now = 100.0

    def local_interfaces():
        nonlocal now
        now += 8.0
        return [LOCAL]

    def open_socket(*_args, **_options):
        pytest.fail("Device socket opened after the status deadline")

    monkeypatch.setattr(ab32, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(ab32, "local_interfaces", local_interfaces)
    monkeypatch.setattr(ab32, "HTTPConnection", open_socket)
    timing, route = ReadTiming(), ReadTiming()
    probe = ab32.DirectProbe(DEVICE_IP, deadline=107.0, route_timing=route)
    with pytest.raises(ab32.DeviceNetworkError) as raised:
        ab32.discover(DEVICE_IP, timing=timing, probe=probe)
    assert raised.value.reason == "timeout"
    assert route.elapsed_ms is not None
    assert timing.timeout_phases == ["before_request"]
    assert timing.retry_count == 0


@pytest.mark.parametrize(
    "phase", ["tcp_connect", "request_send", "response_headers", "response_body"],
)
def test_read_device_identifies_timeout_phase(monkeypatch, phase):
    from contextlib import nullcontext

    def reach(current_phase):
        if phase == current_phase:
            raise TimeoutError

    response = SimpleNamespace(
        status=200, length=0, getheader=lambda _, default: default,
        read=lambda _: reach("response_body"),
    )

    def getresponse():
        reach("response_headers")
        return nullcontext(response)

    connection = SimpleNamespace(
        sock=None, close=lambda: None, connect=lambda: reach("tcp_connect"),
        request=lambda *args, **kwargs: reach("request_send"), getresponse=getresponse,
    )
    monkeypatch.setattr(ab32, "HTTPConnection", lambda *args, **kwargs: connection)
    with pytest.raises(ab32.DeviceNetworkError) as raised:
        ab32.read_device(DEVICE_IP, LOCAL.ip, "/battery", time.monotonic() + 3)
    assert raised.value.reason == "timeout"
    assert raised.value.timeout_phase == phase


def test_direct_read_shares_only_overlapping_requests(monkeypatch):
    monkeypatch.setattr(ab32, "local_interfaces", lambda: [LOCAL])
    started, release, joined = Event(), Event(), Event()
    attempts = []

    class TrackedFuture(Future):
        def result(self, timeout=None):
            joined.set()
            return super().result(timeout)

    def response(*args, **kwargs):
        attempts.append(args[2])
        started.set()
        assert release.wait(2)
        if len(attempts) == 1:
            raise ab32.DeviceNetworkError(
                "simulated timeout", reason="timeout", timeout_phase="response_body",
            )
        return b'{"battery_mv":3711,"battery_pct":62}'

    monkeypatch.setattr(ab32, "Future", TrackedFuture)
    monkeypatch.setattr(ab32, "read_device", response)
    primary, follower = ReadTiming(), ReadTiming()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(ab32.battery, DEVICE_IP, timing=primary)
        assert started.wait(1)
        other = pool.submit(ab32.battery, DEVICE_IP, timing=follower)
        try:
            assert joined.wait(1)
        finally:
            release.set()
        assert first.result() == other.result() == 62
    assert not primary.shared_read and follower.shared_read
    assert primary.retry_count == follower.retry_count == 1
    assert primary.timeout_phases == follower.timeout_phases == ["response_body"]
    assert attempts == ["/battery", "/battery"]
    assert ab32.battery(DEVICE_IP) == 62
    assert attempts == ["/battery", "/battery", "/battery"]


def test_shared_status_read_waits_only_until_its_own_deadline(monkeypatch):
    class LongerRead(Future):
        def result(self, timeout=None):
            assert timeout == 0.25
            raise TimeoutError

    monkeypatch.setattr(ab32, "local_interfaces", lambda: [LOCAL])
    monkeypatch.setattr(ab32, "time", SimpleNamespace(monotonic=lambda: 100.0))
    pending = ab32._PendingRead(LongerRead())
    monkeypatch.setitem(ab32._direct_reads, (DEVICE_IP, LOCAL.ip, ab32.DESCRIPTION_PATH), pending)
    timing = ReadTiming()
    probe = ab32.DirectProbe(DEVICE_IP, deadline=100.25, route_timing=ReadTiming())
    with pytest.raises(ab32.DeviceNetworkError) as raised:
        ab32.discover(DEVICE_IP, timing=timing, probe=probe)
    assert raised.value.reason == "timeout"
    assert timing.shared_read
    assert timing.timeout_phases == ["shared_read_wait"]
    assert not pending.future.done()


def test_incomplete_response_body_is_retried(monkeypatch):
    address = IPv4Address("127.0.0.1")
    requests = []
    full_body = b'{"battery_mv":3711,"battery_pct":62}'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(full_body)))
            self.end_headers()
            self.wfile.write(full_body[:-1] if len(requests) == 1 else full_body)

    with HTTPServer((str(address), 0), Handler) as server:
        monkeypatch.setattr(ab32, "CONTROL_PORT", server.server_port)
        monkeypatch.setattr(ab32, "_route", lambda *args: address)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            assert ab32.battery(address) == 62
            assert len(requests) == 2
        finally:
            server.shutdown()
            thread.join()


def test_description_rejects_generic_devices_and_xml_entities():
    assert ab32.parse_description(DESCRIPTION, DEVICE_IP).udn == UDN
    for invalid in (
        DESCRIPTION.replace(b"YanShiTech", b"Unknown"),
        DESCRIPTION.replace(b"AB_EEG_1234ABCD", b""),
        DESCRIPTION.replace(b'<?xml version="1.0"?>', b"<!DOCTYPE root [<!ENTITY x 'a'>]>"),
        DESCRIPTION.decode()
        .replace('<?xml version="1.0"?>', "<!DOCTYPE root [<!ENTITY x 'a'>]>")
        .encode("utf-16-le"),
    ):
        with pytest.raises(ab32.DeviceNetworkError):
            ab32.parse_description(invalid, DEVICE_IP)


def test_multicast_checks_identity_and_rejects_ambiguous_results(monkeypatch):
    other = IPv4Address("192.168.42.11")
    third = IPv4Address("192.168.42.12")
    other_udn = "uuid:aaaaaaaa-bbbb-cccc-dddd-aaaaaaaaaaaa"
    monkeypatch.setattr(ab32, "local_interfaces", lambda: [LOCAL])
    monkeypatch.setattr(
        ab32,
        "_ssdp_peers",
        lambda _: {
            DEVICE_IP: (LOCAL.ip, UDN),
            other: (LOCAL.ip, other_udn),
            third: (LOCAL.ip, other_udn),
        },
    )

    def response(ip, source, path, deadline):
        assert source == LOCAL.ip and path == "/description.xml"
        if ip == other:
            return DESCRIPTION.replace(UDN.encode(), other_udn.encode())
        if ip == third:
            return DESCRIPTION.replace(b"1234ABCD", b"12345678")
        return DESCRIPTION

    monkeypatch.setattr(ab32, "read_device", response)
    assert ab32.discover() == []
    monkeypatch.setattr(
        ab32,
        "_ssdp_peers",
        lambda _: {
            DEVICE_IP: (LOCAL.ip, UDN),
            third: (LOCAL.ip, other_udn),
        },
    )
    assert [result.ip_address for result in ab32.discover()] == [DEVICE_IP]


@pytest.mark.parametrize(
    ("response", "value"),
    [
        (b'{"battery_mv":0,"battery_pct":0}', 0),
        (b'{"battery_pct":0}', 0),
        (b'{"battery_mv":0,"battery_pct":91}', None),
        (b'{"battery_mv":0,"battery_pct":-99}', None),
        (b'{"battery_mv":3200,"battery_pct":0}', 0),
        (b'{"battery_mv":4187,"battery_pct":91}', 91),
        (b'{"battery_mv":4187,"battery_pct":true}', None),
        (b'{"battery_mv":4187,"battery_pct":-99}', None),
    ],
)
def test_battery_availability(response, value):
    assert ab32.battery_percentage(response) == value


def test_device_http_transport_reads_only_fixed_paths_and_rejects_redirects(monkeypatch):
    requests = []

    class DeviceHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.path == "/description.xml":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(DESCRIPTION)
            else:
                self.send_response(302)
                self.send_header("Location", "/stream/start")
                self.end_headers()

        def do_POST(self):
            requests.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"v1.0.1$$$")

    address = IPv4Address("127.0.0.1")
    with HTTPServer((str(address), 0), DeviceHandler) as server:
        monkeypatch.setattr(ab32, "CONTROL_PORT", server.server_port)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 3
            assert ab32.read_device(address, address, "/description.xml", deadline) == DESCRIPTION
            with pytest.raises(ab32.DeviceNetworkError, match="有效信息"):
                ab32.read_device(address, address, "/battery", deadline)
            with pytest.raises(ValueError, match="Unsupported device path"):
                ab32.read_device(address, address, "/stream/start", deadline)
            with pytest.raises(ValueError, match="Unsupported device diagnostic command"):
                ab32.read_device(address, address, "/command", deadline, read_command="v")
            version = ab32.read_device(address, address, "/command", deadline, read_command="V")
            assert version == b"v1.0.1$$$"
            assert requests == ["/description.xml", "/battery", ("/command", b'{"command": "V"}')]
        finally:
            server.shutdown()
            thread.join()
