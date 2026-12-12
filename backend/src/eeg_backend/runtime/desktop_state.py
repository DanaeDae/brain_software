"""Versioned desktop discovery file; never contains credentials."""

import json
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class DesktopState(BaseModel):
    product: Literal["aible-digital-eeg"] = "aible-digital-eeg"
    protocol: Literal[1] = 1
    instance_id: str
    pid: int
    port: int | None = Field(default=None, ge=1, le=65535)
    status: Literal["starting", "ready", "failed"]
    error: str | None = None

    def identity(self) -> dict:
        return self.model_dump(include={"product", "protocol", "instance_id"})


def write_state(path: Path, state: DesktopState, *, expected_instance: str | None = None) -> bool:
    if expected_instance:
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("instance_id") != expected_instance:
                return False
        except (OSError, ValueError):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.stem, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(state.model_dump_json())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True
