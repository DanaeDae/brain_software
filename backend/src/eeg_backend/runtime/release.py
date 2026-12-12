"""Validated release metadata; installed packages never depend on the launch directory."""

import os
import re
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from eeg_backend.runtime.product_specs import product_profile

SEMVER = (
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-(?:(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
Version = Annotated[str, Field(strict=True, pattern=SEMVER)]


class ReleaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Component(ReleaseModel):
    version: Version


class DesktopComponent(ReleaseModel):
    version: Version | None


class Components(ReleaseModel):
    frontend: Component
    backend: Component
    desktop: DesktopComponent


class DatedRelease(ReleaseModel):
    released_at: datetime | None

    @field_validator("released_at", mode="before")
    @classmethod
    def timezone_required(cls, value):
        if value is None:
            return value
        if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value
        ):
            raise ValueError("发布时间必须是带时区的 ISO 8601 时间")
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.utcoffset() is None:
            raise ValueError("发布时间必须包含时区")
        return parsed


class UpdateRecord(DatedRelease):
    version: Version
    changes: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]] = Field(
        min_length=1
    )


class ReleaseInfo(DatedRelease):
    product_version: Version
    product_spec: str = "full"
    components: Components
    update_history: list[UpdateRecord] = Field(default_factory=list)

    @field_validator("product_spec")
    @classmethod
    def known_product_spec(cls, value: str) -> str:
        product_profile(value)
        return value


class ReleaseInfoError(Exception):
    pass


def development_manifest() -> Path | None:
    package = Path(__file__).resolve().parents[1]
    # Only a source checkout has this exact src layout AND project metadata.
    if package.parent.name == "src" and (package.parents[1] / "pyproject.toml").is_file():
        root = package.parents[2]
        if (root / "package.json").is_file():
            return root / "release.json"
    return None


def packaged_manifest():
    return files("eeg_backend").joinpath("resources/release.json")


def read_release_info() -> ReleaseInfo:
    try:
        source = development_manifest()
        manifest = source if source is not None else packaged_manifest()
        info = ReleaseInfo.model_validate_json(manifest.read_text(encoding="utf-8"))
        override = os.getenv("EEG_PRODUCT_SPEC") if source is not None else None
        if override is not None:
            product_profile(override)
            return info.model_copy(update={"product_spec": override})
        return info
    except (OSError, ValueError) as error:
        raise ReleaseInfoError("版本信息暂不可用") from error
