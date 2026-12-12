"""Capture AB-32 data and manage the device on its private link."""

import json
import logging
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address
from math import isfinite
from select import select
from threading import Timer

from eeg_backend.domain.acquisition import (
    ChannelDescription,
    ChannelInputType,
    DeviceDescriptor,
    Marker,
    SampleBatch,
)
from eeg_backend.domain.acquisition_box import SERIAL_PATTERN, UDN_PATTERN
from eeg_backend.infrastructure.devices import ab32

LOGGER = logging.getLogger(__name__)
DATA_PORT = 7000
LATENCY_MS = 10
CONTROL_TIMEOUT = 2.0
CONNECT_TIMEOUT = 3.0
PREPARE_BUDGET = 15.0
CLEANUP_BUDGET = 8.0
CHANNEL_SETTINGS_BUDGET = 10.0
DRAIN_QUIET = 0.04
DRAIN_BUDGET = 0.25
READ_BYTES = 32 * 1024
FRAME_BYTES = 33
FRAMES_PER_SAMPLE = 4
SELECTORS = "12345678QWERTYUIASDFGHJKZXCVBNML"
RATES = {250: "~6", 500: "~5", 1000: "~4"}
MODES = {8: "M0", 16: "M1", 32: "M2"}
GAINS = (1, 2, 4, 6, 8, 12, 24)
DEFAULT_DEVICE_GAIN = 12
FULL_SCALE_UV = 4_500_000 / (2**23 - 1)


class AB32CaptureError(RuntimeError):
    def __init__(self, reason: str, message: str, *, endpoint: str | None = None):
        self.reason = reason
        self.endpoint = endpoint
        super().__init__(message)


def _request(
    peer: IPv4Address,
    source: IPv4Address,
    method: str,
    path: str,
    data: dict | None,
    timeout: float,
    on_send: Callable[[], None] | None = None,
) -> bytes:
    """One bound HTTP exchange, with an absolute timeout and no redirects or retries."""
    endpoint = f"{method} {path}"
    deadline = time.monotonic() + timeout
    connection = HTTPConnection(
        str(peer), ab32.CONTROL_PORT, timeout=timeout, source_address=(str(source), 0),
    )
    watchdog = None
    try:
        connection.connect()
        watchdog = Timer(
            max(0, deadline - time.monotonic()), ab32.interrupt_socket, (connection.sock,),
        )
        watchdog.daemon = True
        watchdog.start()
        headers = {"Connection": "close"}
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode("ascii")
        if on_send is not None:
            on_send()
        connection.request(method, path, body=body, headers=headers)
        with connection.getresponse() as response:
            if (
                response.status != 200
                or response.getheader("Content-Encoding", "identity").lower() != "identity"
            ):
                raise AB32CaptureError("connection_failed", f"采集盒未确认操作（{endpoint}）。")
            if response.length is not None and response.length > ab32.MAX_BODY:
                raise AB32CaptureError("connection_failed", f"采集盒响应过大（{endpoint}）。")
            result = response.read(ab32.MAX_BODY + 1)
            if len(result) > ab32.MAX_BODY or response.length not in (None, 0):
                raise AB32CaptureError("connection_failed", f"采集盒响应无效（{endpoint}）。")
        if time.monotonic() >= deadline:
            raise TimeoutError
        return result
    except (OSError, HTTPException):
        raise AB32CaptureError(
            "connection_failed", f"采集盒通信中断或超时（{endpoint}）。",
            endpoint=endpoint,
        ) from None
    finally:
        if watchdog is not None:
            watchdog.cancel()
        connection.close()


def _json_object(body: bytes, path: str) -> dict:
    try:
        value = json.loads(body)
        if isinstance(value, dict):
            return value
    except (ValueError, RecursionError):
        pass
    raise AB32CaptureError("connection_failed", f"采集盒返回的数据无效（{path}）。")


@dataclass
class _Sample:
    counts: list[int]
    timestamp: float
    missing_before: int


class _Decoder:
    """Keep one sequence group; discarded frames can never be used in the next sample."""

    def __init__(self):
        self.buffer = bytearray()
        self.number: int | None = None
        self.counts: list[int] = []
        self.frame_count = 0
        self.damaged = False
        self.aligned = True
        self.missing = 0
        self.timestamp = 0.0

    def _finish_group(self, samples: list[_Sample]):
        if self.number is not None:
            if self.frame_count == FRAMES_PER_SAMPLE and not self.damaged:
                samples.append(_Sample(self.counts, self.timestamp, self.missing))
                self.missing = 0
            else:
                self.missing += 1

    def _advance(self, number: int, samples: list[_Sample]):
        self._finish_group(samples)
        if self.number is not None:
            # Sequence numbers are unsigned and wrap after 255.
            self.missing += (number - self.number - 1) & 0xFF
        self.number = number
        self.counts = []
        self.frame_count = 0
        self.damaged = False

    def feed(self, chunk: bytes, timestamp: float) -> list[_Sample]:
        self.buffer.extend(chunk)
        samples: list[_Sample] = []
        offset = 0
        size = len(self.buffer)
        while offset + FRAME_BYTES <= size:
            boundary = offset + FRAME_BYTES
            if self.buffer[offset] != 0xA0 or self.buffer[boundary - 1] not in (0xC0, 0xC1):
                if 0 < self.frame_count < FRAMES_PER_SAMPLE:
                    self.damaged = True
                self.aligned = False
                candidate = self.buffer.find(b"\xa0", offset + 1)
                offset = size if candidate < 0 else candidate
                continue
            if not self.aligned:
                # A payload byte may mimic a header. Demand a second frame boundary
                # before resuming parsing after an alignment failure.
                if boundary == size:
                    break
                if self.buffer[boundary] != 0xA0:
                    offset += 1
                    continue
                self.aligned = True
            number = self.buffer[offset + 1]
            if number != self.number:
                self._advance(number, samples)
            self.frame_count += 1
            self.timestamp = timestamp
            if self.frame_count <= FRAMES_PER_SAMPLE and not self.damaged:
                self.counts.extend(
                    int.from_bytes(self.buffer[i:i + 3], "big", signed=True)
                    for i in range(offset + 2, offset + 26, 3)
                )
            offset = boundary
        del self.buffer[:offset]
        return samples

    def finish(self) -> list[_Sample]:
        samples: list[_Sample] = []
        if len(self.buffer) >= 2 and self.buffer[0] == 0xA0:
            number = self.buffer[1]
            if number != self.number:
                self._advance(number, samples)
            else:
                self.damaged = True
        self._finish_group(samples)
        if len(self.buffer) == 1 and self.buffer[0] == 0xA0 and self.aligned and samples:
            self.missing += 1  # A new frame started after the last complete sample.
        self.buffer.clear()
        return samples


class AB32CaptureAdapter:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self._listener: socket.socket | None = None
        self._data: socket.socket | None = None
        self._control_deadline: float | None = None
        self._cancel_requested: Callable[[], bool] | None = None
        self._written: list[str] = []
        self._prepare_attempted = False
        self._post_attempted = False
        self._prepared = False
        self._start_attempted = False
        self._started = False
        self._stop_attempted = False
        self._drain_until: float | None = None
        self._decoded = _Decoder()
        self._last_sample: _Sample | None = None
        self._finished = False
        self._read_failure: AB32CaptureError | None = None
        self._index = self._sequence = 0
        self._markers: list[tuple[float, float]] = []

    def _validate(self, config: dict) -> None:
        address, serial, udn = (config.get(key) for key in ("device_ip", "serial_number", "udn"))
        rate, channels, gain = (config.get(key) for key in (
            "sample_rate_hz", "channel_count", "gain",
        ))
        if not (
            isinstance(address, str) and len(address) <= 15
            and isinstance(serial, str) and SERIAL_PATTERN.fullmatch(serial)
            and isinstance(udn, str) and UDN_PATTERN.fullmatch(udn)
            and type(rate) is int and rate in RATES
            and type(channels) is int and channels in MODES
            and type(gain) is int and gain in GAINS
        ):
            raise AB32CaptureError("configuration_failed", "AB-32 采集参数无效。")
        try:
            self._peer = IPv4Address(address)
            self._source = ab32.direct_source(self._peer)
        except (ValueError, ab32.DeviceNetworkError):
            raise AB32CaptureError("connection_failed", "AB-32 不在本机直连设备网段。") from None
        self._serial, self._udn = serial.upper(), udn.lower()
        self._rate, self._channels, self._gain = rate, channels, gain
        self._device_gain = DEFAULT_DEVICE_GAIN
        self._scale = FULL_SCALE_UV / DEFAULT_DEVICE_GAIN

    def _check_control(self) -> None:
        if self._cancel_requested and self._cancel_requested():
            raise AB32CaptureError("cancelled", "已取消采集准备。")
        if self._control_deadline is not None and time.monotonic() >= self._control_deadline:
            raise AB32CaptureError("connection_failed", "AB-32 采集盒操作超时。")

    def _http(
        self, method: str, path: str, data: dict | None = None,
        *, on_send: Callable[[], None] | None = None,
    ) -> bytes:
        timeout = CONNECT_TIMEOUT if (method, path) == ("POST", "/tcp") else CONTROL_TIMEOUT
        if self._control_deadline is not None:
            self._check_control()
            timeout = min(timeout, max(0.001, self._control_deadline - time.monotonic()))
        return _request(self._peer, self._source, method, path, data, timeout, on_send)

    def _identify(self) -> None:
        try:
            if ab32.direct_source(self._peer) != self._source:
                raise ab32.DeviceAddressError("采集盒的直连接口已变更。")
            found = ab32.parse_description(
                self._http("GET", ab32.DESCRIPTION_PATH), self._peer,
            )
        except ab32.DeviceNetworkError:
            raise AB32CaptureError("identity_changed", "无法确认 AB-32 采集盒身份。") from None
        if (found.serial_number, found.udn) != (self._serial, self._udn):
            raise AB32CaptureError("identity_changed", "采集盒身份已变更，请重新连接。")

    def _status(self) -> dict:
        state = _json_object(self._http("GET", "/tcp"), "/tcp")
        connected = state.get("connected")
        if type(connected) not in (int, bool) or connected not in (0, 1):
            raise AB32CaptureError("connection_failed", "无法确认采集盒数据连接状态。")
        return state

    def _require_idle(self) -> None:
        if self._status()["connected"]:
            raise AB32CaptureError("device_busy", "采集盒已有数据连接，请先关闭原连接。")

    def _matches_local_socket(self, state: dict) -> bool:
        return (
            type(state.get("connected")) in (int, bool) and state["connected"] == 1
            and state.get("ip_address") == str(self._source)
            and type(state.get("port")) is int and state["port"] == DATA_PORT
        )

    def _peek(self) -> bytes | None:
        if self._data is not None:
            try:
                return self._data.recv(1, socket.MSG_PEEK)
            except BlockingIOError:
                return None
            except OSError:
                pass
        return b""

    def _require_owner(self, state: dict) -> bool:
        waiting = self._peek()
        if waiting == b"" or not self._matches_local_socket(state):
            raise AB32CaptureError("device_busy", "无法确认本次采集的数据连接归属。")
        return bool(waiting)

    def _command(self, command: str, *, on_send: Callable[[], None] | None = None) -> bytes:
        response = self._http("POST", "/command", {"command": command}, on_send=on_send)
        if b"error:" in response.lower():
            raise AB32CaptureError("configuration_failed", "采集盒拒绝了通道或采集配置。")
        return response

    def _channel_command(
        self, selectors: str, source: int, *, on_send: Callable[[], None] | None = None,
    ) -> None:
        gain = GAINS.index(self._device_gain)
        # pd=0, bias=1, SRB2=0 and SRB1=1, with fixed-length framing for selector X.
        self._command(
            "".join(f"x{channel}0{gain}{source}101X" for channel in selectors), on_send=on_send,
        )

    def _set_stream(self, enabled: bool) -> None:
        action, expected = ("start", b"Stream started") if enabled else ("stop", b"Stream stopped")
        if self._http("GET", f"/stream/{action}").strip() != expected:
            raise AB32CaptureError("connection_failed", f"采集盒未确认推流操作（{action}）。")

    def _open_listener(self) -> None:
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._listener.bind((str(self._source), DATA_PORT))
            self._listener.listen(4)
            self._listener.setblocking(False)
        except OSError:
            raise AB32CaptureError("connection_failed", "无法打开 AB-32 数据接收端口。") from None

    def _accept_callback(self, wait: float) -> None:
        if self._listener is None or self._data is not None:
            return
        deadline = time.monotonic() + wait
        untrusted = 0
        while True:
            if wait > 0:
                self._check_control()
            interval = max(0.0, min(0.05, deadline - time.monotonic()))
            if select([self._listener], [], [], interval)[0]:
                try:
                    conn, addr = self._listener.accept()
                except BlockingIOError:
                    return
                if addr[0] == str(self._peer):
                    self._data = conn
                    conn.setblocking(False)
                    self._listener.close()
                    self._listener = None
                    return
                conn.close()
                untrusted += 1
                if wait == 0 and untrusted < 4:
                    continue
            if time.monotonic() >= deadline:
                return

    def _verify_configuration(self) -> None:
        state = _json_object(self._http("GET", "/all"), "/all")
        gains = state.get("gains")
        if (
            state.get("board_connected", True) is not True
            or type(state.get("sample_rate")) is not int or state["sample_rate"] != self._rate
            or not isinstance(gains, list) or len(gains) < self._channels
            or any(type(g) is not int or g != self._device_gain for g in gains[:self._channels])
        ):
            raise AB32CaptureError("configuration_failed", "采集盒采样率或通道增益回读不一致。")

    def prepare(self, config: dict) -> DeviceDescriptor:
        if self._prepare_attempted:
            raise AB32CaptureError("configuration_failed", "本次 AB-32 会话已经准备过。")
        self._prepare_attempted = True
        self._validate(config)
        self._cancel_requested = config.get("cancel_requested")
        if self._cancel_requested is not None and not callable(self._cancel_requested):
            raise AB32CaptureError("configuration_failed", "AB-32 采集参数无效。")
        self._control_deadline = time.monotonic() + PREPARE_BUDGET
        try:
            self._identify()
            self._require_idle()
            self._open_listener()
            self._set_stream(False)
            state = _json_object(self._http("GET", "/excitation?on=0"), "/excitation")
            if state.get("excitation") != "off":
                raise AB32CaptureError("configuration_failed", "采集盒未确认阻抗激励已关闭。")
            self._command(RATES[self._rate])
            mode = self._command(MODES[self._channels]).strip().removesuffix(b"$$$").strip()
            if mode != f"Mode set to {self._channels} channels".encode("ascii"):
                raise AB32CaptureError("configuration_failed", "采集盒未确认通道模式。")
            for first in range(0, self._channels, 8):
                group = SELECTORS[first:first + 8]
                # A lost response cannot prove that none of this batch reached the device.
                self._channel_command(
                    group, source=0, on_send=lambda g=group: self._written.append(g),
                )
            self._verify_configuration()
            self._require_idle()
            state = _json_object(self._http(
                "POST", "/tcp", {"ip": str(self._source), "port": DATA_PORT, "latency": LATENCY_MS},
                on_send=self._mark_post_attempted,
            ), "/tcp")
            if (
                not self._matches_local_socket(state) or state.get("output") != "raw"
                or state.get("delimiter") is not False
            ):
                raise AB32CaptureError("connection_failed", "采集盒未确认原始数据连接。")
            self._accept_callback(1.0)
            if self._data is None:
                raise AB32CaptureError("connection_failed", "未收到选定采集盒的数据连接。")
            self._check_control()
            self._prepared = True
            return DeviceDescriptor(
                source_type="ab32_test",
                device_identity={
                    "model": "AB-32", "serial_number": self._serial, "udn": self._udn,
                    "ip_address": str(self._peer),
                },
                channels=[
                    ChannelDescription(id=str(i), name=f"EEG {i + 1}")
                    for i in range(self._channels)
                ],
                sample_rate_hz=self._rate,
                timestamp_source="host_receive",
                capabilities={"markers": True, "impedance": False, "hardware_counter": True},
            )
        except Exception as preparation_error:
            try:
                self.release()
            except AB32CaptureError as error:
                preparation_error.cleanup_failed = True
                LOGGER.warning("AB-32 preparation rollback: %s", error)
            raise
        finally:
            self._control_deadline = None
            self._cancel_requested = None

    def _mark_post_attempted(self) -> None:
        self._post_attempted = True

    def start(self) -> None:
        if not self._prepared or self._start_attempted:
            raise AB32CaptureError("connection_failed", "AB-32 数据连接未准备就绪。")
        self._identify()
        if self._require_owner(self._status()):
            raise AB32CaptureError("connection_failed", "AB-32 数据连接未处于待启动状态。")
        self._start_attempted = True
        self._set_stream(True)
        self._receive_clock_offset = time.time() - time.monotonic()
        self._started = True

    def resume(self) -> None:
        if self._drain_until is None or not self._finished or self._read_failure is not None:
            raise AB32CaptureError("connection_failed", "AB-32 数据流尚未停止。")
        self._identify()
        if self._require_owner(self._status()):
            raise AB32CaptureError("connection_failed", "AB-32 数据连接未处于待启动状态。")
        # An ambiguous start acknowledgement still requires stop on cleanup.
        self._stop_attempted = False
        self._set_stream(True)
        self._drain_until = None
        self._finished = False
        self._decoded = _Decoder()
        self._markers.clear()

    def set_input_types(self, changes: dict[int, ChannelInputType]) -> None:
        if self._drain_until is None or not self._finished or self._read_failure is not None:
            raise AB32CaptureError("configuration_failed", "请在采集完全暂停后发送硬件设置。")
        self._control_deadline = time.monotonic() + CHANNEL_SETTINGS_BUDGET
        try:
            self._identify()
            if self._require_owner(self._status()):
                raise AB32CaptureError("configuration_failed", "采集盒尚未停止推流。")
            for input_type, source in (("normal", 0), ("test", 5)):
                selectors = "".join(
                    SELECTORS[index] for index, value in changes.items() if value == input_type
                )
                for first in range(0, len(selectors), 8):
                    self._channel_command(selectors[first:first + 8], source)
        finally:
            self._control_deadline = None

    def insert_marker(self, value: float, requested_at: float | None = None) -> None:
        if not self._started or self._drain_until is not None:
            raise AB32CaptureError("connection_failed", "AB-32 当前未在采集。")
        timestamp = time.time() if requested_at is None else requested_at
        if not isfinite(value) or not isfinite(timestamp):
            raise AB32CaptureError("configuration_failed", "采集事件标记无效。")
        self._markers.append((value, timestamp))

    def _collect(self) -> tuple[list[_Sample], bool]:
        if self._data is None:
            return [], True
        if self._drain_until is not None:
            remaining = self._drain_until - time.monotonic()
            if remaining <= 0:
                if self._peek():
                    self._read_failure = AB32CaptureError(
                        "read_timeout", "AB-32 停流后的数据未能读完。",
                    )
                return self._decoded.finish(), True
            if not select([self._data], [], [], min(DRAIN_QUIET, remaining))[0]:
                return self._decoded.finish(), True
        try:
            chunk = self._data.recv(READ_BYTES)
        except BlockingIOError:
            return [], False
        except OSError:
            self._read_failure = AB32CaptureError("stream_disconnected", "断开了 AB-32 数据连接。")
            return self._decoded.finish(), True
        if chunk:
            return self._decoded.feed(chunk, self._receive_clock_offset + time.monotonic()), False
        if self._drain_until is None:
            self._read_failure = AB32CaptureError("stream_disconnected", "断开了 AB-32 数据连接。")
        return self._decoded.finish(), True

    def read_batch(self) -> SampleBatch | None:
        if not self._started:
            return None
        if self._finished:
            if self._read_failure is not None:
                raise self._read_failure
            return None
        while True:
            samples, self._finished = self._collect()
            if self._last_sample is not None:
                samples.insert(0, self._last_sample)
            # Keep one good sample in reserve so loss at the end can be recorded with it.
            self._last_sample = samples.pop() if samples and not self._finished else None
            if samples or self._finished or self._drain_until is None:
                break
        if not samples:
            if self._finished and self._read_failure is not None:
                raise self._read_failure
            return None
        gaps = [
            {
                "sample_index": self._index + i,
                "missing_sample_count": sample.missing_before,
                "reason": "device_sample_gap",
            }
            for i, sample in enumerate(samples) if sample.missing_before
        ]
        if self._finished and self._decoded.missing:
            gaps.append({
                "sample_index": self._index + len(samples),
                "missing_sample_count": self._decoded.missing,
                "reason": "device_sample_gap",
            })
        batch = SampleBatch(
            session_id=self.session_id,
            batch_sequence=self._sequence,
            first_sample_index=self._index,
            sample_count=len(samples),
            timestamps=[sample.timestamp for sample in samples],
            eeg=[
                [sample.counts[channel] * self._scale for sample in samples]
                for channel in range(self._channels)
            ],
            markers=[
                Marker(value=value, requested_at=requested, sample_index=self._index)
                for value, requested in self._markers
            ],
            gaps=gaps,
        )
        self._markers.clear()
        self._sequence += 1
        self._index += len(samples)
        return batch

    def stop(self) -> None:
        if not self._start_attempted or self._stop_attempted:
            return
        try:
            self._identify()
        except AB32CaptureError as error:
            if (
                error.reason != "connection_failed"
                or error.endpoint != f"GET {ab32.DESCRIPTION_PATH}"
            ):
                raise
            # Retry only the read-only identity request, before sending any stop command.
            self._identify()
        state = self._status()
        if state["connected"]:
            self._require_owner(state)
            self._stop_attempted = True
            self._set_stream(False)
        else:
            self._stop_attempted = True
        self._drain_until = time.monotonic() + DRAIN_BUDGET

    def _restore(self) -> None:
        self._identify()
        state = self._status()
        if state["connected"]:
            if not self._post_attempted:
                raise AB32CaptureError("device_busy", "采集盒的数据连接归属已变更。")
            self._accept_callback(0)
            self._require_owner(state)
            if self._start_attempted and not self._stop_attempted:
                self._stop_attempted = True
                try:
                    self._set_stream(False)
                except AB32CaptureError as error:
                    # DELETE /tcp also stops streaming. Recheck ownership before sending it.
                    LOGGER.warning("AB-32 stop before cleanup: %s", error)
                self._require_owner(self._status())
            try:
                self._http("DELETE", "/tcp")
            except AB32CaptureError as error:
                # Never repeat an ambiguous DELETE. An idle read-back allows channel restore.
                LOGGER.warning("AB-32 disconnect response: %s", error)
                self._identify()
            self._require_idle()
        failures = False
        for selectors in self._written:
            try:
                self._channel_command(selectors, source=0)
            except AB32CaptureError as error:
                failures = True
                LOGGER.warning("AB-32 channel restore: %s", error)
                # Do not resend a failed write. Only continue other groups if still idle.
                self._identify()
                self._require_idle()
        if failures:
            raise AB32CaptureError("cleanup_failed", "未能确认通道已恢复为正常输入。")

    def release(self) -> None:
        self._cancel_requested = None
        self._control_deadline = time.monotonic() + CLEANUP_BUDGET
        try:
            if self._written or self._post_attempted:
                self._restore()
        except (AB32CaptureError, OSError) as error:
            reason = getattr(error, "reason", "socket_error")
            LOGGER.warning("AB-32 cleanup did not complete (%s)", reason)
            raise AB32CaptureError(
                "cleanup_failed", "未能确认采集盒已退出测试状态，请检查设备连接。",
            ) from None
        finally:
            self._control_deadline = None
            if self._listener is not None:
                self._listener.close()
                self._listener = None
            if self._data is not None:
                self._data.close()
                self._data = None
            self._prepared = self._started = self._post_attempted = False
            self._written.clear()
