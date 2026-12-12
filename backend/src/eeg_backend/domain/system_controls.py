from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Percentage = Annotated[int, Field(strict=True, ge=0, le=100)]


class VolumeState(BaseModel):
    supported: bool
    value: Percentage | None = None
    muted: bool | None = None
    device_id: str | None = None
    device_name: str | None = None
    reason: str = ""


class DisplayState(BaseModel):
    id: str
    name: str
    supported: bool
    value: Percentage | None = None
    reason: str = ""


class ControlsState(BaseModel):
    platform: str
    volume: VolumeState
    displays: list[DisplayState]
    brightness_reason: str = ""


class VolumeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Percentage
    device_id: str = Field(min_length=1, max_length=512)


class BrightnessInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Percentage
    display_id: str = Field(min_length=1, max_length=128)


class SystemControlError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)
