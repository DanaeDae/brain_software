import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from eeg_backend.domain.examination_configuration import DeviceInfo
from eeg_backend.domain.settings import AcquisitionBoxInfo

SERIAL_PATTERN = re.compile(r"AB_EEG_[0-9A-F]{8}", re.IGNORECASE | re.ASCII)
UDN_PATTERN = re.compile(
    r"uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE | re.ASCII,
)

TimeoutPhase = Literal[
    "before_request", "shared_read_wait", "tcp_connect", "request_send", "response_headers",
    "response_body",
]
ProbeId = Annotated[str, Field(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")]

ImpedanceState = Literal[
    "OK", "WARN", "BAD", "OPEN", "SAT", "RAIL", "REF!", "OFF", "SHORT", "TEST", "MUX", "NONE"
]
ImpedanceValue = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class ImpedanceInput(BaseModel, extra="forbid"):
    device_id: Annotated[int, Field(gt=0, strict=True)]
    session_id: UUID


class ImpedanceResult(BaseModel):
    model_config = ConfigDict(strict=True)

    window_seq: Annotated[int, Field(ge=0)]
    kohm: Annotated[list[ImpedanceValue | None], Field(min_length=32, max_length=32)]
    state: Annotated[list[ImpedanceState], Field(min_length=32, max_length=32)]


class ImpedanceSnapshot(BaseModel):
    reading: ImpedanceResult | None


@dataclass
class ReadTiming:
    elapsed_ms: int | None = None
    retry_count: int = 0
    timeout_phases: list[TimeoutPhase] = field(default_factory=list)
    shared_read: bool = False

    @contextmanager
    def measure(self) -> Iterator[None]:
        started = monotonic()
        try:
            yield
        finally:
            self.elapsed_ms = (self.elapsed_ms or 0) + int((monotonic() - started) * 1000)


@dataclass
class ProbeTiming:
    identity: ReadTiming = field(default_factory=ReadTiming)
    battery: ReadTiming = field(default_factory=ReadTiming)
    diagnostic: ReadTiming = field(default_factory=ReadTiming)
    route: ReadTiming = field(default_factory=ReadTiming)
    overview: ReadTiming = field(default_factory=ReadTiming)
    tcp_status: ReadTiming = field(default_factory=ReadTiming)


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ip_address: IPv4Address | None = None
    connection_port: Literal[80] = 80

    @field_validator("ip_address", mode="before")
    @classmethod
    def parse_ip(cls, value: object) -> IPv4Address | None:
        if value is None or isinstance(value, IPv4Address):
            return value
        if not isinstance(value, str) or len(value) > 15:
            raise ValueError("请输入设备 IPv4 地址")
        return IPv4Address(value)

    @field_validator("connection_port", mode="before")
    @classmethod
    def require_http_port(cls, value: object) -> object:
        if type(value) is not int or value != 80:
            raise ValueError("AB-32 使用 HTTP 端口 80")
        return value


class Candidate(BaseModel):
    name: str
    device_type: Literal["AB-32"] = "AB-32"
    serial_number: str
    udn: str
    ip_address: IPv4Address
    connection_port: Literal[80] = 80


class PairInput(SearchInput):
    ip_address: IPv4Address
    serial_number: Annotated[str, Field(max_length=15)]
    udn: Annotated[str, Field(max_length=41)]
    expected_paired_device_id: Annotated[int, Field(gt=0)] | None

    @field_validator("serial_number")
    @classmethod
    def valid_serial(cls, value: str) -> str:
        if not SERIAL_PATTERN.fullmatch(value):
            raise ValueError("设备序列号无效")
        return value.upper()

    @field_validator("udn")
    @classmethod
    def valid_udn(cls, value: str) -> str:
        if not UDN_PATTERN.fullmatch(value):
            raise ValueError("设备标识无效")
        return value.lower()


class PairResult(BaseModel):
    settings: AcquisitionBoxInfo
    device: DeviceInfo
    battery_pct: int | None = None


class StatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    include_battery: bool = False
    confirm_only: bool = False
    probe_id: ProbeId | None = None


class DeviceStatus(BaseModel):
    device_id: int | None = None
    online: bool | None = None
    board_connected: bool | None = None
    tcp_connected: bool | None = None
    battery_pct: int | None = None


DiagnosticOperation = Literal[
    "firmware", "description", "overview", "wifi", "board", "battery", "device_log",
    "tcp_status", "version", "registers",
]


ConnectionState = Literal[
    "connected", "connect_failed", "manual_disconnect", "probe_failed",
    "probe_recovered", "probe_lost", "pairing_changed",
]


class ConnectionEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    device_id: Annotated[int, Field(gt=0, lt=2**63)]
    state: ConnectionState
    probe_id: ProbeId | None = None
