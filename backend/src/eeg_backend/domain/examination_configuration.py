from ipaddress import ip_address
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Name = Annotated[str, Field(min_length=1, max_length=128)]
Count = Annotated[int, Field(strict=True, ge=0, le=9223372036854775807)]
Positive = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class DeviceInput(InputModel):
    name: Name
    device_type: Name
    serial_number: Annotated[str, Field(max_length=128)] | None = None
    ip_address: Annotated[str, Field(max_length=45)] | None = None
    channel_count: Positive
    default_sample_rate: Positive
    connection_port: Annotated[int, Field(strict=True, ge=1, le=65535)] | None = None
    disabled: bool = False

    @field_validator("serial_number", "ip_address", mode="before")
    @classmethod
    def blank_to_none(cls, value):
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("ip_address")
    @classmethod
    def normalize_ip(cls, value):
        return str(ip_address(value)) if value is not None else None


class DeviceInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    device_type: str
    serial_number: str | None
    ab32_udn: str | None = None
    ip_address: str | None
    channel_count: int
    default_sample_rate: int
    created_at: int
    updated_at: int
    disabled_at: int | None
    connection_port: int | None = None
    connection_status: Literal["not_connected"] = "not_connected"
    connection_supported: Literal[False] = False


class DeviceSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    name: str
    device_type: str
    serial_number: str | None
    ip_address: str | None
    channel_count: Positive
    default_sample_rate: Positive
    actual_channel_count: Positive
    actual_sample_rate: Positive


class FrozenExaminationConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    patient_id: str
    device_id: Positive
    device_snapshot: DeviceSnapshot


class ExaminationIndexInput(InputModel):
    eeg_number: Annotated[str, Field(min_length=1, max_length=64)]
    recorded_at: Count
    duration_seconds: Positive
    filename: Annotated[str, Field(min_length=1, max_length=255)]
    storage_key: Annotated[str, Field(min_length=1, max_length=500)]
    size_bytes: Count


class RecordConfiguration(BaseModel):
    device_id: int | None
    device_snapshot: DeviceSnapshot | None
    legacy_device_name: str
    channel_count: int
    sample_rate: int
