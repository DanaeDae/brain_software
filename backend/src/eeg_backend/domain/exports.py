"""Export boundaries; public views never contain filesystem paths."""

from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from eeg_backend.domain.acquisition import SourceType

ExportFormat = Literal["edf", "bdf"]
ExportStage = Literal["validating", "scanning", "writing", "verifying", "packing"]
ExportState = Literal[
    "validating", "scanning", "writing", "verifying", "packing", "ready", "failed", "cancelled"
]
RUNNING_EXPORT_STATES = {"validating", "scanning", "writing", "verifying", "packing"}


class ExportError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class ExportCancelled(Exception):
    pass


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: ExportFormat = "edf"
    request_key: UUID


class ExportRecordReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: str = Field(min_length=1, max_length=64, strict=True)
    record_id: int = Field(gt=0, strict=True)


class BatchExportRequest(ExportRequest):
    records: list[ExportRecordReference] = Field(min_length=2, max_length=100)

    @model_validator(mode="after")
    def unique_records(self):
        if len({record.record_id for record in self.records}) != len(self.records):
            raise ValueError("重复的检查记录")
        return self


class ExportLimits(BaseModel):
    timeout_seconds: float = 900
    ttl_seconds: float = 900
    max_jobs: int = 10
    max_bytes: int = 2 * 1024**3
    reserve_bytes: int = 256 * 1024**2
    max_json_bytes: int = 16 * 1024**2
    max_annotations: int = 100_000
    max_annotation_bytes: int = 4 * 1024**2
    block_bytes: int = 1024**2


class ExportSource(BaseModel):
    record_id: int
    eeg_number: str | None = None
    patient_id: str
    recording_patient_id: str | None = None
    session_id: str
    recording_dir: Path
    patient: dict = Field(default_factory=dict)
    device: dict = Field(default_factory=dict)
    source_type: SourceType


class ExportFile(BaseModel):
    sha256: str | None = None
    path: Path
    filename: str
    size_bytes: int
    sample_count: int
    sample_rate: int
    channel_count: int


class ExportFailure(BaseModel):
    code: str
    message: str


class ExportJobView(BaseModel):
    sha256: str | None = None
    job_id: str
    record_id: int
    record_count: int = 1
    completed_count: int = 0
    current_record_id: int | None = None
    format: ExportFormat
    state: ExportState = "validating"
    stage: ExportStage | None = "validating"
    progress: float = Field(default=0, ge=0, le=1)
    filename: str | None = None
    estimated_bytes: int | None = None
    size_bytes: int | None = None
    warnings: list[str] = Field(default_factory=list)
    error: ExportFailure | None = None
