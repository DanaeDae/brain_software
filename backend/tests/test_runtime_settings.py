import sys
from pathlib import Path

from eeg_backend.runtime.settings import Settings


def test_windows_default_database_uses_shared_product_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("EEG_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    assert Settings().database_path == tmp_path / "Aible/DigitalEEG/data/app.sqlite3"


def test_data_directory_environment_overrides_default(tmp_path, monkeypatch):
    monkeypatch.setenv("EEG_DATA_DIR", str(tmp_path))
    assert Settings().database_path == tmp_path / "app.sqlite3"


def test_non_windows_keeps_existing_default(monkeypatch):
    monkeypatch.delenv("EEG_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert Settings().database_path == Path.home() / ".digital-eeg-demo/app.sqlite3"
