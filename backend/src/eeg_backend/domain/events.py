"""Shared event library and sample-bound playback annotations."""

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from eeg_backend.domain.patients import PatientError

EventError = PatientError


def uid(value):
    return str(UUID(str(value)))


UID = Annotated[str, BeforeValidator(uid)]
Positive = Annotated[int, Field(strict=True, ge=1)]
Sample = Annotated[int, Field(strict=True, ge=0)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EventDefinitionCreate(Input):
    event_uid: UID
    name: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=64)
    color: str

    @field_validator("code")
    @classmethod
    def code_valid(cls, value):
        if not re.fullmatch(r"(?=.*[A-Z])[A-Z0-9_]+|[A-Z]{2,3}-(?:0[1-9]|[1-9][0-9]{1,2})", value):
            raise ValueError("编码须为 EYE-01 格式，或含大写字母的字母、数字、下划线组合")
        return value

    @field_validator("color")
    @classmethod
    def color_valid(cls, value):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("颜色格式应为 #RRGGBB")
        return value.upper()


class EventDefinitionUpdate(EventDefinitionCreate):
    version: Positive


class EventDefinitionDelete(Input):
    event_uid: UID
    version: Positive


class EventDefinitionBatch(Input):
    created: list[EventDefinitionCreate] = Field(default_factory=list, max_length=500)
    updated: list[EventDefinitionUpdate] = Field(default_factory=list, max_length=500)
    deleted: list[EventDefinitionDelete] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def unique_uids(self):
        ids = [x.event_uid for x in self.created + self.updated + self.deleted]
        if len(ids) != len(set(ids)):
            raise ValueError("批次中的事件不能重复")
        return self


class Audit(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    created_by: int | None
    created_at: int
    updated_by: int | None
    updated_at: int | None
    deleted_by: int | None
    deleted_at: int | None


class EventDefinitionRead(Audit):
    event_uid: str
    name: str
    code: str
    color: str
    type: Literal["preset", "custom"]


class MarkerCreate(Input):
    marker_uid: UID
    event_uid: UID
    event_version: Positive
    sample_index: Sample


class MarkerMove(Input):
    version: Positive
    sample_index: Sample


class MarkerDelete(Input):
    version: Positive


class MarkerRead(Audit):
    marker_uid: str
    examination_uid: str
    event_uid: str
    sample_index: int
    event_name_snapshot: str
    event_code_snapshot: str
    event_color_snapshot: str
    created_by: int


class MarkerQuery(Input):
    start_sample: int = Field(ge=0)
    end_sample: int = Field(ge=0)
    limit: int = Field(default=200, ge=1, le=500)
    cursor: str | None = None


class MarkerPage(BaseModel):
    items: list[MarkerRead]
    next_cursor: str | None = None
