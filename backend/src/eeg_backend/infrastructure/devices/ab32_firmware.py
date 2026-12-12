"""Firmware envelope validation and the documented AB-32 HTTP update protocol."""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from io import BytesIO
from ipaddress import IPv4Address
from struct import error as StructError
from threading import Timer
from uuid import uuid4

from esptool.bin_image import ESP32C5FirmwareImage
from esptool.util import FatalError

from eeg_backend.infrastructure.devices import ab32

MAX_IMAGE_SIZE = 0x330000
VERSION = r"v\d{1,5}\.\d{1,5}\.\d{1,5}(?:[-+][A-Za-z0-9.-]{1,32})?"
BUILD_TIME = r"[A-Z][a-z]{2} +\d{1,2} \d{4} \d{2}:\d{2}:\d{2}"
IMAGE_BUILD = re.compile(
    rb"\x00(" + VERSION.encode() + rb") \((" + BUILD_TIME.encode() + rb")\)\x00",
)
Progress = Callable[[str, int], None]


class FirmwareError(Exception):
    def __init__(self, message: str, *, uncertain: bool = False):
        super().__init__(message)
        self.uncertain = uncertain


@dataclass(frozen=True)
class Version:
    version: str
    build_time: str


@dataclass(frozen=True)
class Image:
    data: bytes
    version: Version
    min_revision: int
    max_revision: int


def parse_image(data: bytes, *, partition: bool = False) -> Image:
    try:
        if not 64 <= len(data) <= MAX_IMAGE_SIZE or data[32:36] != b"\x32\x54\xcd\xab":
            raise ValueError
        image = ESP32C5FirmwareImage(BytesIO(data))
        if (
            image.chip_id != 23 or not image.append_digest or image.data_length is None
            or image.checksum != image.calculate_checksum()
            or image.stored_digest != image.calc_digest
        ):
            raise ValueError
        length = image.data_length + 32
        if not partition and length != len(data):
            raise ValueError
        payload = data[:length]
        builds = set(IMAGE_BUILD.findall(payload))
        if b"AB-32\0" not in payload or b"C5V2\0" not in payload or len(builds) != 1:
            raise ValueError
        version, build = builds.pop()
        return Image(
            payload, Version(version.decode(), " ".join(build.decode().split())),
            image.min_rev_full, image.max_rev_full,
        )
    except (ValueError, EOFError, StructError, FatalError):
        raise FirmwareError("固件文件无效，请选择厂家发布的 AB-32 C5V2 固件。") from None


@dataclass(frozen=True)
class WifiTarget:
    ip: IPv4Address
    serial: str
    udn: str


def _identify(target: WifiTarget) -> None:
    candidates = ab32.discover(target.ip)
    if not candidates or (candidates[0].serial_number, candidates[0].udn) != (
        target.serial, target.udn,
    ):
        raise FirmwareError("采集盒身份已变化，请重新连接。")


def _read_build(target: WifiTarget) -> tuple[Version, str | None]:
    _identify(target)
    try:
        fields = json.loads(ab32.read_control(target.ip, "/all"))
    except (ValueError, RecursionError):
        raise FirmwareError("无法读取采集盒版本。") from None
    if not isinstance(fields, dict) or fields.get("name") != "AB-32":
        raise FirmwareError("无法确认采集盒型号。")
    version, build = fields.get("version"), fields.get("build_time")
    if (
        not isinstance(version, str) or not re.fullmatch(VERSION, version)
        or not isinstance(build, str) or not re.fullmatch(BUILD_TIME, build)
    ):
        raise FirmwareError("无法读取采集盒版本和构建时间。")
    token = fields.get("ota_token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Fa-f0-9]{8}", token):
        token = None
    return Version(version, " ".join(build.split())), token


def read_wifi_version(target: WifiTarget) -> Version:
    return _read_build(target)[0]


def _upload(target: WifiTarget, token: str, data: bytes, progress: Progress) -> None:
    boundary = uuid4().hex
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="firmware"; filename="firmware.bin"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    suffix = f"\r\n--{boundary}--\r\n".encode()
    connection = HTTPConnection(
        str(target.ip), ab32.CONTROL_PORT, timeout=12,
        source_address=(str(ab32.direct_source(target.ip)), 0),
    )
    timer = None
    sent = False
    try:
        connection.connect()
        timer = Timer(90, ab32.interrupt_socket, (connection.sock,))
        timer.daemon = True
        timer.start()
        connection.putrequest("POST", f"/update?token={token}")
        connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        connection.putheader("Content-Length", str(len(prefix) + len(data) + len(suffix)))
        connection.putheader("Connection", "close")
        connection.endheaders()
        sent = True
        connection.send(prefix)
        for offset in range(0, len(data), 16384):
            end = min(offset + 16384, len(data))
            connection.send(data[offset:end])
            progress("writing", 15 + 60 * end // len(data))
        connection.send(suffix)
        with connection.getresponse() as response:
            if response.status != 200:
                message = {
                    400: "采集盒拒绝了该固件文件。",
                    401: "采集盒升级授权已失效，请刷新后重试。",
                    409: "供电不足，请接上 USB 电源或将电量充至 30% 以上。",
                    500: "采集盒写入或校验失败。",
                }.get(response.status, "采集盒返回了无法确认的结果。")
                raise FirmwareError(message, uncertain=response.status not in (400, 401, 409, 500))
    except (OSError, HTTPException):
        raise FirmwareError(
            "固件传输中断。" if sent else "无法连接采集盒，请检查网络。", uncertain=sent,
        ) from None
    finally:
        if timer:
            timer.cancel()
        connection.close()


def confirmed_wifi_boot(
    before: tuple[Version, str | None],
    after: tuple[Version, str | None],
    expected: Version,
    *,
    acknowledged: bool = True,
) -> bool:
    return (
        (acknowledged or before[0] != expected) and after[0] == expected and bool(after[1])
        and (after[1] or "").upper() != (before[1] or "").upper()
    )


def upgrade_wifi(target: WifiTarget, image: Image, progress: Progress) -> Version:
    before = _read_build(target)
    token = before[1]
    if token is None:
        raise FirmwareError("当前采集盒固件未提供 Wi-Fi 升级授权。")
    battery = ab32.diagnostic_read(target.ip, "battery")
    level = battery.get("battery_pct")
    if not (
        battery.get("battery_charging") is True or battery.get("battery_full") is True
        or type(level) is int and 30 < level <= 100
    ):
        raise FirmwareError("请接上 USB 电源或将采集盒电量充至 30% 以上。")
    if ab32.diagnostic_read(target.ip, "tcp_status").get("connected") not in (0, False):
        raise FirmwareError("采集盒数据通道正在使用或状态未知，请停止采集后再升级。")
    if _read_build(target) != before:
        raise FirmwareError("采集盒状态已变化，请刷新后重试。")
    progress("writing", 15)
    acknowledged = True
    try:
        _upload(target, token, image.data, progress)
    except FirmwareError as error:
        if not error.uncertain:
            raise
        acknowledged = False
    progress("rebooting", 85)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            after = _read_build(target)
        except (FirmwareError, ab32.DeviceNetworkError):
            continue
        if confirmed_wifi_boot(before, after, image.version, acknowledged=acknowledged):
            return after[0]
    raise FirmwareError("尚未确认重启后的固件，请重新连接采集盒并刷新版本。", uncertain=True)
