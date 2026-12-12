from datetime import date, datetime, timedelta, timezone
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

BEIJING = timezone(timedelta(hours=8))


class PatientInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    birth_date: date
    sex: Literal["male", "female", "unknown"]
    disease_type: str = Field(default="", max_length=100)
    onset_date: date | None = None
    clinical_notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        today = datetime.now(BEIJING).date()
        if self.birth_date > today:
            raise ValueError("出生日期不能晚于今天")
        if self.onset_date and (self.onset_date < self.birth_date or self.onset_date > today):
            raise ValueError("首次发病日期应在出生日期至今天之间")
        return self


class PatientWriteInput(PatientInput):
    """Current archive writes; legacy patient snapshots remain readable."""

    sex: Literal["male", "female"]
    disease_type: str = Field(min_length=1, max_length=20)
    onset_date: date
    clinical_notes: str = Field(default="", max_length=150)


class PatientSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_uid: str
    patient_code: str
    name: str
    display_name: str = ""
    birth_date: date
    sex: Literal["male", "female", "unknown"]
    disease_type: str
    created_at: int
    last_assessment_at: int | None = None


class PatientDetail(PatientSummary):
    onset_date: date | None
    clinical_notes: str


class PatientPage(BaseModel):
    items: list[PatientSummary]
    total: int
    page: int
    page_size: int


class PatientFilters(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    keyword: str = Field(default="", max_length=80)
    patient_id: str = Field(default="", max_length=64)
    name: str = Field(default="", max_length=64)
    created_from: date | None = None
    created_to: date | None = None
    assessment_from: date | None = None
    assessment_to: date | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        for start, end in [
            (self.created_from, self.created_to),
            (self.assessment_from, self.assessment_to),
        ]:
            if start and end and start > end:
                raise ValueError("开始日期不能晚于结束日期")
        return self


class PatientDeletion(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


class RecordSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    examination_uid: str | None = None
    patient_uid: str = ""
    patient_code: str = ""
    device_name: str
    eeg_number: str
    recorded_at: int
    ended_at: int
    duration_seconds: int
    channel_count: int
    sample_rate: int
    filename: str
    source_type: str = "legacy"
    size_bytes: int
    available: bool = False
    patient_id: str = ""
    patient_name: str = ""


class RecordDetail(RecordSummary):
    file_path: str | None = None


class RecordFilters(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    keyword: str = Field(default="", max_length=64)
    patient_id: str = Field(default="", max_length=64)
    patient_name: str = Field(default="", max_length=64)
    eeg_number: str = Field(default="", max_length=64)
    device_name: str = Field(default="", max_length=128)
    recorded_from: date | None = None
    recorded_to: date | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        if self.recorded_from and self.recorded_to and self.recorded_from > self.recorded_to:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class RecordPage(BaseModel):
    items: list[RecordSummary]
    total: int
    page: int
    page_size: int


class PatientError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail
        super().__init__(detail)
