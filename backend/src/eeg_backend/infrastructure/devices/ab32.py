"""AB-32 discovery and bounded device requests on private IPv4 links."""

import json
import math
import re
import socket
import time
from collections import Counter
from concurrent.futures import Future
from contextlib import ExitStack
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from selectors import EVENT_READ, DefaultSelector
from threading import BoundedSemaphore, Lock, Timer
from xml.etree import ElementTree

import psutil

from eeg_backend.domain.acquisition_box import (
    SERIAL_PATTERN,
    UDN_PATTERN,
    Candidate,
    DiagnosticOperation,
    ReadTiming,
    TimeoutPhase,
)

SEARCH_TARGET = "urn:schemas-upnp-org:device:Basic:1"
MULTICAST = ("239.255.255.250", 1900)
SEARCH_REQUEST = (
    f"M-SEARCH * HTTP/1.1\r\nHOST: {MULTICAST[0]}:{MULTICAST[1]}\r\n"
    f'MAN: "ssdp:discover"\r\nMX: 2\r\nST: {SEARCH_TARGET}\r\n\r\n'
).encode("ascii")
DEVICE_NAMESPACE = "{urn:schemas-upnp-org:device-1-0}"
DESCRIPTION_PATH = "/description.xml"
BATTERY_PATH = "/battery"
DIAGNOSTIC_READ_PATHS = {
    "firmware": "/", "overview": "/all", "wifi": "/wifi", "board": "/board",
    "battery": BATTERY_PATH, "device_log": "/log", "tcp_status": "/tcp",
}
READ_PATHS = {DESCRIPTION_PATH, *DIAGNOSTIC_READ_PATHS.values()}
IMPEDANCE_PATHS = {"/impedance", "/excitation?on=1", "/excitation?on=0"}
READ_COMMANDS = {"version": "V", "registers": "K"}
DEVICE_STATE_FIELDS = (
    "board_connected", "board_type", "build", "build_time", "hardware", "heap", "latency",
    "num_channels", "sample_rate", "version", "gains",
)
DIAGNOSTIC_FIELDS = {
    "overview": DEVICE_STATE_FIELDS, "wifi": DEVICE_STATE_FIELDS, "board": DEVICE_STATE_FIELDS,
    "battery": ("battery_mv", "battery_pct", "battery_charging", "battery_full", "battery_temp_c"),
    "tcp_status": ("connected", "delimiter", "ip_address", "output", "port", "latency"),
}
SECRET_LINE = re.compile(r"token|password|passwd|passphrase|secret|ssid|credential|密码|密钥", re.I)
CONTROL_PORT = 80
PRIVATE_NETWORKS = tuple(
    IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
MAX_DATAGRAM = 4096
MAX_BODY = 16 * 1024
MAX_CANDIDATES = 16
DISCOVERY_WINDOW = 2.1
PROBE_TIMEOUT = 1.25
DIRECT_ATTEMPT_TIMEOUT = 2.0
DIRECT_READ_BUDGET = 3.25
# Allow two full attempts plus a small margin for route checks and transport retry delay.
BATTERY_READ_BUDGET = 4.25
TRANSPORT_RETRY_DELAY = 0.15
SEARCH_TIMEOUT = 5.5
TRANSIENT_READ_FAILURES = {"timeout", "http_read_failed"}
_search_slot = BoundedSemaphore(1)
_probe_slots = BoundedSemaphore(4)


@dataclass
class _PendingRead:
    future: Future[bytes]
    timing: ReadTiming = field(default_factory=ReadTiming)


_direct_reads_lock = Lock()
_direct_reads: dict[tuple[IPv4Address, IPv4Address, str], _PendingRead] = {}


class DeviceNetworkError(Exception):
    reason = "network_error"

    def __init__(
        self, message: str, *, reason: str | None = None, timeout_phase: TimeoutPhase | None = None,
    ):
        super().__init__(message)
        if reason is not None:
            self.reason = reason
        self.timeout_phase = timeout_phase


class DeviceAddressError(DeviceNetworkError):
    reason = "off_link"


class DeviceNetworkBusy(DeviceNetworkError):
    reason = "busy"


def _private(ip: IPv4Address) -> bool:
    return any(ip in network for network in PRIVATE_NETWORKS)


def local_interfaces() -> list[IPv4Interface]:
    try:
        stats = psutil.net_if_stats()
        interfaces = {
            IPv4Interface(f"{address.address}/{address.netmask}")
            for name, addresses in psutil.net_if_addrs().items()
            if name in stats and stats[name].isup
            for address in addresses
            if address.family == socket.AF_INET and address.netmask
        }
    except (OSError, ValueError):
        raise DeviceNetworkError(
            "无法读取本机网络，请检查设备网络后重试。", reason="interfaces_unavailable",
        ) from None
    return sorted(
        (interface for interface in interfaces if _private(interface.ip)),
        key=lambda interface: (-interface.network.prefixlen, interface.ip),
    )


def _on_link(peer: IPv4Address, interface: IPv4Interface) -> bool:
    network = interface.network
    if network.prefixlen < 31 and peer in (network.network_address, network.broadcast_address):
        return False
    return _private(peer) and peer in network


def _route(peer: IPv4Address, interfaces: list[IPv4Interface]) -> IPv4Address:
    if all(peer != interface.ip for interface in interfaces):
        for interface in interfaces:
            if _on_link(peer, interface):
                return interface.ip
    raise DeviceAddressError("请输入与本机直连设备网段中的 IPv4 地址。")


def direct_source(peer: IPv4Address) -> IPv4Address:
    return _route(peer, local_interfaces())


@dataclass
class DirectProbe:
    peer: IPv4Address
    deadline: float
    route_timing: ReadTiming
    _source: IPv4Address | None = field(default=None, init=False)

    def source_address(self, *, refresh: bool = False) -> IPv4Address:
        # One status request verifies identity and reads state on the same local route.
        if self._source is None or refresh:
            with self.route_timing.measure():
                self._source = direct_source(self.peer)
        return self._source


def ssdp_identity(packet: bytes, peer: IPv4Address) -> str | None:
    if len(packet) > MAX_DATAGRAM:
        return None
    try:
        first, *lines = packet.decode("ascii").splitlines()
    except (UnicodeError, ValueError):
        return None
    if first.split()[:2] != ["HTTP/1.1", "200"]:
        return None
    headers: dict[str, str] = {}
    for line in lines:
        if not line:
            break
        name, sep, value = line.partition(":")
        key = name.strip().lower()
        if not sep or key in headers:
            return None
        headers[key] = value.strip()
    locations = (f"http://{peer}{DESCRIPTION_PATH}", f"http://{peer}:80{DESCRIPTION_PATH}")
    udn, separator, target = headers.get("usn", "").lower().partition("::")
    if (
        headers.get("location") not in locations
        or headers.get("st") != SEARCH_TARGET
        or not separator
        or target != SEARCH_TARGET.lower()
        or not UDN_PATTERN.fullmatch(udn)
    ):
        return None
    return udn


def _ssdp_peers(
    interfaces: list[IPv4Interface],
) -> dict[IPv4Address, tuple[IPv4Address, str]]:
    peers: dict[IPv4Address, tuple[IPv4Address, str]] = {}
    conflicts: set[IPv4Address] = set()
    local_ips = {interface.ip for interface in interfaces}
    with ExitStack() as stack:
        selector = stack.enter_context(DefaultSelector())
        for interface in interfaces:
            channel = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            try:
                channel.bind((str(interface.ip), 0))
                channel.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, interface.ip.packed)
                channel.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                channel.sendto(SEARCH_REQUEST, MULTICAST)
            except OSError:
                channel.close()
                continue
            channel.setblocking(False)
            selector.register(channel, EVENT_READ, interface)
        if not selector.get_map():
            raise DeviceNetworkError(
                "无法发送设备搜索，请检查本机设备网络。", reason="discovery_send_failed",
            )
        deadline = time.monotonic() + DISCOVERY_WINDOW
        while time.monotonic() < deadline and len(peers) < MAX_CANDIDATES:
            for key, _ in selector.select(max(0, deadline - time.monotonic())):
                try:
                    packet, sender = key.fileobj.recvfrom(MAX_DATAGRAM + 1)
                except OSError:
                    continue
                peer = IPv4Address(sender[0])
                interface = key.data
                if peer in local_ips or not _on_link(peer, interface):
                    continue
                identity = ssdp_identity(packet, peer)
                if identity is None:
                    continue
                if peer in peers and peers[peer][1] != identity:
                    conflicts.add(peer)
                peers.setdefault(peer, (interface.ip, identity))
                if len(peers) >= MAX_CANDIDATES:
                    break
    return {ip: entry for ip, entry in peers.items() if ip not in conflicts}


def interrupt_socket(transport: socket.socket) -> None:
    try:
        transport.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def read_device(
    peer: IPv4Address, source: IPv4Address, path: str, deadline: float,
    *, attempt_timeout: float = PROBE_TIMEOUT, read_command: str | None = None,
) -> bytes:
    if read_command is not None:
        if path != "/command" or read_command not in READ_COMMANDS.values():
            raise ValueError("Unsupported device diagnostic command")
    elif path not in READ_PATHS and path not in IMPEDANCE_PATHS:
        raise ValueError("Unsupported device path")
    if not _probe_slots.acquire(blocking=False):
        raise DeviceNetworkBusy("设备查询繁忙，请稍后重试。")
    phase: TimeoutPhase = "before_request"
    try:
        end = min(deadline, time.monotonic() + attempt_timeout)
        timeout = end - time.monotonic()
        if timeout <= 0:
            raise TimeoutError
        connection = HTTPConnection(
            str(peer), CONTROL_PORT, timeout=timeout, source_address=(str(source), 0)
        )
        try:
            phase = "tcp_connect"
            connection.connect()
            timer = Timer(max(0, end - time.monotonic()), interrupt_socket, (connection.sock,))
            timer.daemon = True
            timer.start()
            try:
                headers = {"Connection": "close"}
                phase = "request_send"
                if read_command is None:
                    connection.request("GET", path, headers=headers)
                else:
                    headers["Content-Type"] = "application/json"
                    body = json.dumps({"command": read_command}).encode()
                    connection.request("POST", path, body=body, headers=headers)
                phase = "response_headers"
                with connection.getresponse() as response:
                    if path == "/excitation?on=1" and response.status == 409:
                        raise DeviceNetworkError(
                            "采集盒处于模拟信号模式，无法测量阻抗。", reason="impedance_simulation",
                        )
                    if path in IMPEDANCE_PATHS and response.status == 404:
                        raise DeviceNetworkError("当前采集盒固件不支持阻抗接口，请核对固件版本。")
                    if (
                        response.status != 200
                        or response.getheader("Content-Encoding", "identity").lower() != "identity"
                    ):
                        raise DeviceNetworkError(
                            "设备未返回有效信息。", reason="http_invalid_response",
                        )
                    phase = "response_body"
                    body = response.read(MAX_BODY + 1)
                    incomplete = response.length not in (0, None)
                if len(body) > MAX_BODY:
                    raise DeviceNetworkError("设备响应过大或超时。", reason="response_too_large")
                if time.monotonic() >= end:
                    raise DeviceNetworkError(
                        "设备响应过大或超时。", reason="timeout", timeout_phase=phase,
                    )
                if incomplete:
                    raise DeviceNetworkError("设备响应中断，请重试。", reason="http_read_failed")
                return body
            finally:
                timer.cancel()
        finally:
            connection.close()
    except (OSError, HTTPException) as error:
        timed_out = isinstance(error, TimeoutError) or time.monotonic() >= end
        raise DeviceNetworkError(
            "无法读取设备信息，请检查 IP 和设备网络。",
            reason="timeout" if timed_out else "http_read_failed",
            timeout_phase=phase if timed_out else None,
        ) from None
    finally:
        _probe_slots.release()


def parse_description(body: bytes, peer: IPv4Address) -> Candidate:
    try:
        payload = body.decode("utf-8")
        if (
            len(body) > MAX_BODY
            or "\0" in payload
            or "<!DOCTYPE" in payload
            or "<!ENTITY" in payload
        ):
            raise ValueError
        root = ElementTree.fromstring(payload)
    except (ValueError, ElementTree.ParseError):
        raise DeviceNetworkError("设备描述无效。", reason="invalid_description") from None
    device = root.find(f"{DEVICE_NAMESPACE}device")
    if root.tag != f"{DEVICE_NAMESPACE}root" or device is None:
        raise DeviceNetworkError("设备描述无效。", reason="invalid_description")

    def field(name: str) -> str:
        return (device.findtext(f"{DEVICE_NAMESPACE}{name}") or "").strip()

    serial = field("serialNumber")
    udn = field("UDN")
    model = field("modelName") or field("modelNumber")
    if (
        field("deviceType") != SEARCH_TARGET
        or field("manufacturer").casefold() != "yanshitech"
        or model.upper() != "AB-32"
        or not SERIAL_PATTERN.fullmatch(serial)
        or not UDN_PATTERN.fullmatch(udn)
    ):
        raise DeviceNetworkError(
            "该地址未返回可识别的 AB-32 设备标识。", reason="unrecognized_device",
        )
    name = " ".join(field("friendlyName").split())
    return Candidate(
        name=name if name and len(name) <= 128 else "AB-32",
        serial_number=serial.upper(),
        udn=udn.lower(),
        ip_address=peer,
    )


def _read_direct(
    peer: IPv4Address, path: str, *, timing: ReadTiming | None = None,
    probe: DirectProbe | None = None,
) -> bytes:
    budget = BATTERY_READ_BUDGET if path == BATTERY_PATH else DIRECT_READ_BUDGET
    if probe is None:
        deadline = time.monotonic() + budget
        source = direct_source(peer)
    else:
        if probe.peer != peer:
            raise ValueError("Device probe target mismatch")
        source = probe.source_address()
        deadline = min(probe.deadline, time.monotonic() + budget)
    if path not in (DESCRIPTION_PATH, BATTERY_PATH):
        return _read_with_retry(peer, source, path, deadline, timing, probe=probe)

    key = (peer, source, path)
    with _direct_reads_lock:
        pending = _direct_reads.get(key)
        shared = pending is not None
        if pending is None:
            pending = _direct_reads[key] = _PendingRead(Future())
    shared_wait_expired = False
    try:
        if shared:
            try:
                return pending.future.result(timeout=max(0, deadline - time.monotonic()))
            except TimeoutError:
                shared_wait_expired = True
                raise DeviceNetworkError(
                    "设备查询超时，请重试。", reason="timeout", timeout_phase="shared_read_wait",
                ) from None
        try:
            try:
                body = _read_with_retry(peer, source, path, deadline, pending.timing, probe=probe)
            finally:
                with _direct_reads_lock:
                    del _direct_reads[key]
        except BaseException as error:
            pending.future.set_exception(error)
            raise
        else:
            pending.future.set_result(body)
            return body
    finally:
        if timing is not None:
            timing.shared_read = shared
            if shared_wait_expired:
                timing.timeout_phases.append("shared_read_wait")
            else:
                timing.retry_count = pending.timing.retry_count
                timing.timeout_phases.extend(pending.timing.timeout_phases)


def read_control(peer: IPv4Address, path: str) -> bytes:
    return _read_direct(peer, path)


def _read_with_retry(
    peer: IPv4Address, source: IPv4Address, path: str, deadline: float, timing: ReadTiming | None,
    *, probe: DirectProbe | None = None,
) -> bytes:
    retries = 0
    while True:
        if timing is not None:
            timing.retry_count = retries
        try:
            return read_device(peer, source, path, deadline, attempt_timeout=DIRECT_ATTEMPT_TIMEOUT)
        except DeviceNetworkError as error:
            if timing is not None and error.timeout_phase is not None:
                timing.timeout_phases.append(error.timeout_phase)
            if (
                retries or error.reason not in TRANSIENT_READ_FAILURES
                or time.monotonic() >= deadline
            ):
                raise
            if (
                error.reason == "http_read_failed"
                and deadline - time.monotonic() > TRANSPORT_RETRY_DELAY
            ):
                time.sleep(TRANSPORT_RETRY_DELAY)
        checked_source = (
            direct_source(peer) if probe is None else probe.source_address(refresh=True)
        )
        # A matching private IP on another interface does not establish device identity.
        if checked_source != source:
            raise DeviceNetworkError("设备网络已变化，请重试。", reason="route_changed")
        retries += 1


def discover(
    peer: IPv4Address | None = None, *, timing: ReadTiming | None = None,
    probe: DirectProbe | None = None,
) -> list[Candidate]:
    if peer is not None:
        description = _read_direct(peer, DESCRIPTION_PATH, timing=timing, probe=probe)
        return [parse_description(description, peer)]
    interfaces = local_interfaces()
    deadline = time.monotonic() + SEARCH_TIMEOUT
    if not interfaces:
        raise DeviceNetworkError(
            "未找到本机设备网段，请检查网络连接。", reason="no_private_interfaces",
        )
    if not _search_slot.acquire(blocking=False):
        raise DeviceNetworkBusy("设备搜索正在进行，请稍后重试。")
    try:
        results = []
        for address, (source, udn) in _ssdp_peers(interfaces).items():
            try:
                body = read_device(address, source, DESCRIPTION_PATH, deadline)
                candidate = parse_description(body, address)
            except DeviceNetworkError:
                continue
            if candidate.udn == udn:
                results.append(candidate)
            if time.monotonic() >= deadline:
                break
        serial_counts = Counter(device.serial_number for device in results)
        udn_counts = Counter(device.udn for device in results)
        return [
            device
            for device in results
            if serial_counts[device.serial_number] == udn_counts[device.udn] == 1
        ]
    finally:
        _search_slot.release()


def battery_percentage(body: bytes) -> int | None:
    try:
        status = json.loads(body)
    except (ValueError, RecursionError):
        return None
    if not isinstance(status, dict):
        return None
    return battery_percentage_from_fields(status)


def battery_percentage_from_fields(status: dict) -> int | None:
    voltage, percentage = status.get("battery_mv"), status.get("battery_pct")
    if type(percentage) is not int or not 0 <= percentage <= 100:
        return None
    if percentage > 0 and (type(voltage) is not int or voltage <= 0):
        return None
    return percentage


def battery(
    peer: IPv4Address, *, timing: ReadTiming | None = None, probe: DirectProbe | None = None,
) -> int | None:
    return battery_percentage(_read_direct(peer, BATTERY_PATH, timing=timing, probe=probe))


def diagnostic_read(
    peer: IPv4Address, operation: DiagnosticOperation, *, timing: ReadTiming | None = None,
    probe: DirectProbe | None = None,
) -> dict:
    command = READ_COMMANDS.get(operation)
    if command is None:
        body = _read_direct(peer, DIAGNOSTIC_READ_PATHS[operation], timing=timing, probe=probe)
    else:
        source = _route(peer, local_interfaces())
        try:
            body = read_device(
                peer, source, "/command", time.monotonic() + DIRECT_ATTEMPT_TIMEOUT,
                attempt_timeout=DIRECT_ATTEMPT_TIMEOUT, read_command=command,
            )
        except DeviceNetworkError as error:
            if timing is not None and error.timeout_phase is not None:
                timing.timeout_phases.append(error.timeout_phase)
            raise
    if operation not in DIAGNOSTIC_FIELDS:
        lines = body[:2048].decode("utf-8", "replace").splitlines()
        if command and any(line.startswith("Error:") for line in lines):
            raise DeviceNetworkError(
                "采集盒拒绝诊断命令，请检查设备状态。", reason="device_command_rejected",
            )
        safe_lines = ("[已屏蔽敏感信息]" if SECRET_LINE.search(line) else line for line in lines)
        return {"text": "\n".join(safe_lines)}
    try:
        fields = json.loads(body)
    except (ValueError, RecursionError):
        fields = None
    if not isinstance(fields, dict):
        raise DeviceNetworkError("设备诊断响应格式无效。", reason="http_invalid_response")
    return {
        key: fields[key] for key in DIAGNOSTIC_FIELDS[operation]
        if key in fields and _diagnostic_value(key, fields[key])
    }


def _diagnostic_value(key: str, value: object) -> bool:
    if key == "gains":
        return (
            isinstance(value, list)
            and len(value) <= 32
            and all(type(gain) is int for gain in value)
        )
    if isinstance(value, str):
        return len(value) <= 128 and not SECRET_LINE.search(value)
    return type(value) in (bool, int) or (type(value) is float and math.isfinite(value))
