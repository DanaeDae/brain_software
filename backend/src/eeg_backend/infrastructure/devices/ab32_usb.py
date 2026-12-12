"""AB-32 C5V2 dual-slot service update over Espressif USB Serial/JTAG."""

import binascii
import hashlib
import re
import struct
import time
from contextlib import contextmanager
from dataclasses import dataclass

from esptool import cmds
from esptool.util import FatalError
from serial.tools.list_ports import comports

from eeg_backend.infrastructure.devices.ab32_firmware import (
    MAX_IMAGE_SIZE,
    FirmwareError,
    Image,
    Progress,
    Version,
    parse_image,
)

SECTOR_SIZE = 0x1000
TABLE_OFFSET = 0x8000
FLASH_SIZE = 0x800000
# Observed on AB-32 C5V2. Other layouts require a separately verified update procedure.
OTA_OFFSET = 0xe000
SLOT_OFFSETS = (0x10000, 0x340000)
USB_ID = (0x303a, 0x1001)


@dataclass(frozen=True)
class UsbTarget:
    port: str
    serial: str

    @property
    def identity(self) -> str:
        return self.serial


def find_target() -> UsbTarget | None:
    ports = [port for port in comports() if (port.vid, port.pid) == USB_ID]
    if len(ports) > 1:
        raise FirmwareError("检测到多个 Type-C 设备，请只连接要升级的采集盒。")
    if not ports:
        return None
    port = ports[0]
    serial = (port.serial_number or "").replace(":", "").upper()
    if not re.fullmatch(r"[0-9A-F]{12}", serial):
        raise FirmwareError("无法确认 Type-C 设备标识，请重新连接数据线后重试。")
    return UsbTarget(port.device, serial)


@dataclass(frozen=True)
class BootChoice:
    slot: int
    sector: int
    sequence: int
    state: int


def _crc(data: bytes) -> int:
    return binascii.crc32(data, 0xffffffff)


def boot_choice(data: bytes) -> BootChoice:
    if len(data) == 2 * SECTOR_SIZE:
        records = []
        for sector in range(2):
            offset = sector * SECTOR_SIZE
            seq, state, crc = struct.unpack_from("<I20xII", data, offset)
            if (
                0 < seq < 0xffffffff and state in (0, 1, 2, 0xffffffff)
                and crc == _crc(data[offset:offset + 4])
            ):
                records.append(BootChoice((seq - 1) % 2, sector, seq, state))
        if records and not (len(records) == 2 and records[0].sequence == records[1].sequence):
            return max(records, key=lambda record: record.sequence)
    raise FirmwareError("无法确认采集盒的启动分区。")


def next_boot(current: BootChoice) -> tuple[int, bytes]:
    sequence = current.sequence + 1
    if sequence >= 0xffffffff:
        raise FirmwareError("采集盒启动记录已达到支持的上限。")
    checksum = _crc(struct.pack("<I", sequence))
    return 1 - current.sector, struct.pack("<I20xII", sequence, 0, checksum).ljust(
        SECTOR_SIZE, b"\xff",
    )


def _check_layout(table: bytes) -> None:
    error = "采集盒分区布局与 AB-32 C5V2 不匹配。"
    if len(table) != SECTOR_SIZE:
        raise FirmwareError(error)
    entries = []
    for pos in range(0, 0xc00, 32):
        marker = table[pos:pos + 2]
        if marker == b"\xeb\xeb" and table[pos + 16:pos + 32] == hashlib.md5(
            table[:pos],
        ).digest():
            break
        if marker != b"\xaa\x50":
            raise FirmwareError(error)
        _, kind, subtype, offset, size, _, flags = struct.unpack_from("<HBBII16sI", table, pos)
        entries.append((kind, subtype, offset, size, flags))
    else:
        raise FirmwareError(error)
    expected = [
        (0, 0x10, SLOT_OFFSETS[0], MAX_IMAGE_SIZE, 0),
        (0, 0x11, SLOT_OFFSETS[1], MAX_IMAGE_SIZE, 0),
        (1, 0, OTA_OFFSET, 2 * SECTOR_SIZE, 0),
    ]
    relevant = [entry for entry in entries if entry[0] == 0 or entry[:2] == (1, 0)]
    end = TABLE_OFFSET + SECTOR_SIZE
    for _, _, offset, size, _ in sorted(entries, key=lambda entry: entry[2]):
        if offset < end or size <= 0:
            raise FirmwareError(error)
        end = offset + size
    if sorted(relevant) != expected or end > FLASH_SIZE:
        raise FirmwareError(error)


@contextmanager
def _connected(target: UsbTarget):
    if find_target() != target:
        raise FirmwareError("Type-C 设备已变化，请重新连接并确认。")
    with cmds.detect_chip(target.port, connect_attempts=2) as esp:
        try:
            if (
                esp.CHIP_NAME != "ESP32-C5" or esp.secure_download_mode
                or esp.get_secure_boot_enabled() or esp.get_flash_encryption_enabled()
            ):
                raise FirmwareError("连接的设备不支持此 Type-C 升级方式。")
            mac = bytes(esp.read_mac("BASE_MAC")).hex().upper()
            if mac != target.serial:
                raise FirmwareError("Type-C 设备身份已变化，请重新确认。")
            revision = esp.get_chip_revision()
            stub = cmds.run_stub(esp)
            cmds.attach_flash(stub)
            yield stub, mac, revision
        finally:
            cmds.reset_chip(esp)


def _inspect(esp) -> tuple[BootChoice, Image]:
    _check_layout(cmds.read_flash(esp, TABLE_OFFSET, SECTOR_SIZE, no_progress=True))
    active = boot_choice(cmds.read_flash(esp, OTA_OFFSET, 2 * SECTOR_SIZE, no_progress=True))
    if active.state not in (2, 0xffffffff):
        raise FirmwareError("采集盒上一轮启动尚未确认，请等待设备启动。")
    image = parse_image(
        cmds.read_flash(esp, SLOT_OFFSETS[active.slot], MAX_IMAGE_SIZE, no_progress=True),
        partition=True,
    )
    return active, image


def read_usb_version(target: UsbTarget) -> Version:
    try:
        with _connected(target) as (esp, _, _):
            return _inspect(esp)[1].version
    except (OSError, FatalError):
        raise FirmwareError("无法读取 Type-C 采集盒，请检查数据线。") from None


def upgrade_usb(target: UsbTarget, image: Image, progress: Progress) -> Version:
    switched = False
    try:
        with _connected(target) as (esp, mac, revision):
            active, _ = _inspect(esp)
            if revision < image.min_revision or (
                image.max_revision not in (0, 0xffff) and revision > image.max_revision
            ):
                raise FirmwareError("固件与采集盒的芯片版本不匹配。")
            sector, record = next_boot(active)
            address = SLOT_OFFSETS[1 - active.slot]
            progress("writing", 25)
            cmds.write_flash(esp, [(address, image.data)], compress=True, no_progress=True)
            progress("verifying", 70)
            cmds.verify_flash(esp, [(address, image.data)])
            progress("rebooting", 85)
            switched = True
            cmds.write_flash(
                esp, [(OTA_OFFSET + sector * SECTOR_SIZE, record)], no_progress=True,
            )
        # Allow two watchdog intervals for the new application to validate its trial boot.
        time.sleep(30)
        with _connected(target) as (esp, restarted_mac, _):
            if restarted_mac != mac:
                raise FirmwareError("采集盒已更换，无法确认升级结果。", uncertain=True)
            selected = boot_choice(cmds.read_flash(
                esp, OTA_OFFSET, 2 * SECTOR_SIZE, no_progress=True,
            ))
            if selected == BootChoice(1 - active.slot, sector, active.sequence + 1, 2):
                verified = parse_image(cmds.read_flash(
                    esp, SLOT_OFFSETS[selected.slot], len(image.data), no_progress=True,
                ))
                if verified.data == image.data:
                    return verified.version
    except FirmwareError as error:
        if switched and not error.uncertain:
            raise FirmwareError("采集盒重启结果待确认。", uncertain=True) from None
        raise
    except (OSError, FatalError):
        raise FirmwareError(
            "采集盒重启结果待确认。" if switched else "Type-C 传输未完成，请检查数据线。",
            uncertain=switched,
        ) from None
    if selected == active:
        raise FirmwareError("采集盒仍从原固件启动，请核对固件文件。")
    raise FirmwareError("尚未确认新固件启动，请核对采集盒状态。", uncertain=True)
