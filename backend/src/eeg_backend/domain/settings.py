import json
import math
from ipaddress import ip_address
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from eeg_backend.domain.acquisition import BandpassSettings

InstitutionText = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, max_length=128)
]


class BandpassPresetInput(BandpassSettings):
    name: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=20)
    ]


class BandpassPresetInfo(BandpassSettings):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class InstitutionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    institution_name: InstitutionText
    department_name: InstitutionText


class InstitutionInfo(InstitutionInput):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    updated_at: int | None
    updated_by: int | None


# Physical dimensions are expressed in CSS pixels/mm, not bitmap pixels/mm.

Scale = Annotated[
    float, Field(strict=True, ge=96 / 25.4 * 0.7, le=96 / 25.4 * 4, allow_inf_nan=False)
]
Port = Annotated[int, Field(strict=True, ge=1, le=65535)]


class ScreenCalibrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context_key: Annotated[str, StringConstraints(strict=True, max_length=256)]
    horizontal_px_per_mm: Scale | None
    vertical_px_per_mm: Scale | None

    @field_validator("context_key")
    @classmethod
    def normalize_context(cls, value):
        try:
            parts = json.loads(value)
        except (ValueError, TypeError):
            raise ValueError("屏幕上下文无效") from None
        if not isinstance(parts, list) or len(parts) != 5:
            raise ValueError("屏幕上下文无效")
        if any(type(item) not in (int, float) or not math.isfinite(item) for item in parts):
            raise ValueError("屏幕上下文无效")
        if (
            any(not float(item).is_integer() for item in parts[:4])
            or parts[0] <= 0
            or parts[1] <= 0
            or parts[4] <= 0
        ):
            raise ValueError("屏幕上下文无效")
        return json.dumps(
            [int(item) if float(item).is_integer() else item for item in parts],
            separators=(",", ":"),
        )

    @field_validator("horizontal_px_per_mm", "vertical_px_per_mm", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("校准比例无效")
        return value


class ScreenCalibrationInfo(ScreenCalibrationInput):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    updated_at: int
    updated_by: int | None


class ScreenCalibrationImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ScreenCalibrationInput] = Field(max_length=256)


class AcquisitionBoxInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_ip: Annotated[str, StringConstraints(strict=True, max_length=45)] | None
    search_port: Port | None

    @field_validator("search_ip")
    @classmethod
    def normalize_ip(cls, value):
        if value is None or not value.strip():
            return None
        return str(ip_address(value.strip()))

    @model_validator(mode="after")
    def complete_endpoint(self):
        if (self.search_ip is None) != (self.search_port is None):
            raise ValueError("请同时填写设备 IP 和端口，或同时清空")
        return self


class AcquisitionBoxInfo(AcquisitionBoxInput):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    paired_device_id: int | None
    paired_at: int | None
    updated_at: int | None
    updated_by: int | None


# CT30 wiring table in the 261103 cap specification, ordered by hardware channel.
MONTAGE_ELECTRODES = (
    "CPz Cz Fz AFz C3 C4 CP3 CP4 FC3 FC4 Fpz FCz T7 T8 Pz Oz "
    "Fp1 Fp2 F3 F4 F7 F8 FT7 FT8 TP7 TP8 P3 P4 O1 O2 P7 P8"
).split()
_ELECTRODE_NAMES_BY_CASE = {name.lower(): name for name in MONTAGE_ELECTRODES}
_ELECTRODE_NAMES_BY_CASE.update({"fc7": "FT7", "fc8": "FT8"})


def standard_electrode_name(name: str) -> str:
    return _ELECTRODE_NAMES_BY_CASE.get(name.lower(), name)


class MontageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    channel_count: Literal[8, 16, 32]
    reference_mode: Literal["ears", "average", "custom"]
    custom_reference: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    electrodes: Annotated[list[str], Field(min_length=8, max_length=32)]
    version: Annotated[int, Field(strict=True, ge=0, lt=2**63 - 1)]

    @field_validator("electrodes")
    @classmethod
    def standardize_electrodes(cls, values: list[str]) -> list[str]:
        return [standard_electrode_name(name) for name in values]

    @model_validator(mode="after")
    def validate_mapping(self):
        electrodes = set(self.electrodes)
        if (
            len(self.electrodes) != self.channel_count
            or len(electrodes) != self.channel_count
            or not electrodes.issubset(MONTAGE_ELECTRODES)
        ):
            raise ValueError("每个通道必须绑定一个不同的有效电极")
        if (self.reference_mode == "custom") != (self.custom_reference is not None):
            raise ValueError("自定义模式须填写参考电极")
        return self


class MontageInfo(MontageInput):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
