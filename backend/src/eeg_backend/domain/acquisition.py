"""Versioned acquisition boundary shared by workers, persistence and HTTP."""

from enum import StrEnum
from math import isfinite
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from eeg_backend.domain.events import UID, Input, Positive


class SessionState(StrEnum):
    PREPARING = "preparing"
    READY = "ready"
    RECORDING = "recording"
    PAUSING = "pausing"
    PAUSED = "paused"
    RESUMING = "resuming"
    STOPPING = "stopping"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


ACTIVE_STATES = ("preparing", "ready", "recording", "pausing", "paused", "resuming", "stopping")
# The retired source identifier is still part of the on-disk recording format.
SourceType = Literal["synthetic", "ab32_test"]
INTERNAL_RECORD_SOURCES = frozenset({"synthetic", "ab32_test"})
ChannelInputType = Literal["normal", "test"]


class ChannelInputSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_types: list[ChannelInputType] = Field(min_length=1, max_length=32)


class ChannelInputState(ChannelInputSettings):
    confirmed: bool = True


class ChannelDescription(BaseModel):
    id: str
    name: str
    signal_type: str = "eeg"
    unit: str = "µV"


class DeviceDescriptor(BaseModel):
    schema_version: Literal[1] = 1
    source_type: SourceType = "synthetic"
    device_identity: dict
    channels: list[ChannelDescription] = Field(min_length=1)
    sample_rate_hz: int = Field(gt=0)
    timestamp_source: Literal["device", "sdk_host", "host_receive"]
    capabilities: dict[str, bool] = Field(default_factory=dict)


class LiveMarkerInput(Input):
    marker_uid: UID
    event_uid: UID
    event_version: Positive


class LiveEventSnapshot(LiveMarkerInput):
    name: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=64)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class Marker(BaseModel):
    value: float = Field(allow_inf_nan=False)
    sample_index: int | None = None
    requested_at: float | None = None
    event: LiveEventSnapshot | None = None


class RecordingPause(BaseModel):
    sample_index: int = Field(strict=True, ge=0)
    duration_seconds: float = Field(strict=True, ge=0, allow_inf_nan=False)


class SampleBatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    batch_sequence: int = Field(ge=0)
    first_sample_index: int = Field(ge=0)
    sample_count: int = Field(gt=0)
    timestamps: list[float]
    eeg: list[list[float]] = Field(min_length=1)
    markers: list[Marker] = Field(default_factory=list)
    gaps: list[dict] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_samples(self) -> Self:
        if len(self.timestamps) != self.sample_count or any(
            len(channel) != self.sample_count for channel in self.eeg
        ):
            raise ValueError("样本维度与计数不一致")
        if not all(isfinite(v) for row in [self.timestamps, *self.eeg] for v in row):
            raise ValueError("样本包含非有限数值")
        return self


class AcquisitionError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


CutoffFrequency = Annotated[float, Field(strict=True, ge=0.01, le=100, allow_inf_nan=False)]
BandpassOrder = Annotated[int, Field(strict=True, ge=1, le=4)]
DEFAULT_BANDPASS_ORDER = 4


class _BandpassCutoffs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    low_hz: CutoffFrequency | None = None
    high_hz: CutoffFrequency | None = None
    bandpass_order: BandpassOrder | None = None

    @model_validator(mode="after")
    def check_bandpass(self) -> Self:
        low, high = self.low_hz, self.high_hz
        if low is None and high is None and self.bandpass_order is not None:
            raise ValueError("设置滤波阶数需要启用至少一侧截止频率")
        if low is not None and high is not None and low >= high:
            raise ValueError("低截止频率应小于高截止频率")
        return self


class BandpassSettings(_BandpassCutoffs):
    low_hz: CutoffFrequency = Field()
    high_hz: CutoffFrequency = Field()
    bandpass_order: BandpassOrder = DEFAULT_BANDPASS_ORDER


class PreviewFilterSettings(_BandpassCutoffs):
    notch: Literal["off", "power50", "narrow50"]


class PrepareSessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: str = Field(min_length=1, max_length=32)
    device_id: int | None = Field(default=None, gt=0)
    request_key: str = Field(pattern=r"^[a-fA-F0-9-]{36}$")
    duration_minutes: int | None = Field(default=None, ge=1, le=99, strict=True)
    channel_count: Literal[8, 16, 32]
    preview_filters: PreviewFilterSettings | None = None
    source_type: Literal["ab32_test"] = "ab32_test"
    sample_rate_hz: Literal[250, 500, 1000]
    gain: Literal[1, 2, 4, 6, 8, 12, 24]
    reference: Literal["ears", "cpz", "average", "custom"]
    custom_reference: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def check_reference(self) -> Self:
        if self.reference == "custom":
            if not self.custom_reference or not self.custom_reference.strip():
                raise ValueError("请输入自定义参考电极")
            self.custom_reference = self.custom_reference.strip()
        elif self.custom_reference is not None:
            raise ValueError("自定义参考电极仅适用于自定义参考")
        return self


class SessionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    examination_uid: str | None = None
    examination_code: str | None = None
    state: SessionState
    patient_id: str
    descriptor: DeviceDescriptor | None = None
    snapshot: dict | None = None
    sample_count: int = 0
    started_at: int | None = None
    ended_at: int | None = None
    paused_at: float | None = None
    paused_seconds: float = 0
    pause_revision: int = 0
    error: dict | None = None
    source_type: SourceType = "synthetic"
