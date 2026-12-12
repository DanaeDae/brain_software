import json
import sys

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from eeg_backend.cli import main
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.persistence.models import User
from eeg_backend.runtime.settings import Settings


def test_database_initialization_does_not_create_builtin_account(tmp_path, monkeypatch):
    monkeypatch.setenv("EEG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["eeg_backend.cli", "init-db"])
    main()
    engine = build_engine(Settings(data_dir=tmp_path))
    try:
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(User)) == 0
    finally:
        engine.dispose()


def test_fixed_demo_account_provisioning_is_not_available(tmp_path, monkeypatch):
    monkeypatch.setenv("EEG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["eeg_backend.cli", "create-demo-user"])
    with pytest.raises(SystemExit) as reason:
        main()
    assert reason.value.code == 2
    assert not (tmp_path / "app.sqlite3").exists()


def test_current_user_server_initializes_database_and_binds_only_loopback(tmp_path, monkeypatch):
    import uvicorn

    from eeg_backend.platform.windows import system_controls

    monkeypatch.setattr(system_controls, "current_session_id", lambda: 1)
    monkeypatch.setenv("EEG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["eeg_backend.cli", "serve", "--port", "8123"])
    started = {}

    def run(app, **options):
        started.update(app=app, **options)

    monkeypatch.setattr(uvicorn, "run", run)
    main()
    assert (tmp_path / "app.sqlite3").exists()
    app = started.pop("app")
    assert app.state.settings.database_path == tmp_path / "app.sqlite3"
    assert started == {
        "host": "127.0.0.1",
        "port": 8123,
        "workers": 1,
    }
    log = next((tmp_path / "logs").glob("backend-*.jsonl"))
    assert [json.loads(line)["event_code"] for line in log.read_text().splitlines()] == [
        "backend_starting", "backend_shutdown",
    ]


@pytest.mark.parametrize("port", ["0", "65536"])
def test_current_user_server_rejects_invalid_port_before_database_changes(
    tmp_path, monkeypatch, port
):
    monkeypatch.setenv("EEG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["eeg_backend.cli", "serve", "--port", port])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not (tmp_path / "app.sqlite3").exists()


def test_current_user_server_rejects_session_zero_before_database_changes(tmp_path, monkeypatch):
    from eeg_backend.platform.windows import system_controls

    monkeypatch.setenv("EEG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["eeg_backend.cli", "serve"])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(system_controls, "current_session_id", lambda: 0)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert not (tmp_path / "app.sqlite3").exists()
