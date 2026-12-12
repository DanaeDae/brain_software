import os
import sys
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_data_dir() -> Path:
    if sys.platform == "win32":
        program_data = os.environ.get("PROGRAMDATA")
        if not program_data:
            raise RuntimeError("无法确定 ProgramData 目录，请设置 PROGRAMDATA 或 EEG_DATA_DIR")
        return Path(program_data) / "Aible" / "DigitalEEG" / "data"
    return Path.home() / ".digital-eeg-demo"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EEG_", extra="ignore")

    data_dir: Path = Field(default_factory=default_data_dir)
    session_ttl_seconds: int = 8 * 60 * 60
    cookie_secure: bool = False
    disk_warning_bytes: int = Field(default=2 * 1024**3, gt=0)
    allowed_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    integration_bind: str = "127.0.0.1"
    integration_hostname: str | None = None
    integration_tls_cert: Path | None = None
    integration_tls_key: Path | None = None

    @property
    def database_path(self) -> Path:
        return self.data_dir.expanduser().resolve() / "app.sqlite3"
