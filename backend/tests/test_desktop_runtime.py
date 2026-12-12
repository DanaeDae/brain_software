import errno
import json
import socket
import subprocess
import sys

import pytest

from eeg_backend.runtime.desktop import acquire_instance_lock, bind_loopback, run_desktop
from eeg_backend.runtime.desktop_state import DesktopState, write_state
from eeg_backend.runtime.settings import Settings


def test_bind_falls_back_only_on_address_in_use():
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        with bind_loopback(occupied.getsockname()[1]) as actual:
            assert actual.getsockname()[0] == "127.0.0.1"
            assert actual.getsockname()[1] != occupied.getsockname()[1]


def test_bound_socket_is_retained_until_server_takes_over():
    with bind_loopback(0) as actual, socket.socket() as competitor:
        with pytest.raises(OSError):
            competitor.bind(actual.getsockname())


def test_binding_permission_error_does_not_fallback(monkeypatch):
    class DeniedSocket:
        def setsockopt(self, *args):
            pass

        def bind(self, address):
            raise PermissionError(errno.EACCES, "denied")

        def close(self):
            pass

    monkeypatch.setattr(socket, "socket", lambda *args: DeniedSocket())
    with pytest.raises(PermissionError):
        bind_loopback(8000)


def test_second_process_cannot_own_same_data_directory(tmp_path):
    code = (
        "from pathlib import Path; from eeg_backend.runtime.desktop import acquire_instance_lock; "
        f"lock = acquire_instance_lock(Path({str(tmp_path)!r})); "
        "print('owned' if lock else 'busy'); lock and lock.close()"
    )
    with acquire_instance_lock(tmp_path):
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "busy"
    with acquire_instance_lock(tmp_path) as lock:
        assert lock is not None


def test_state_is_atomic_and_owned_by_instance(tmp_path):
    path = tmp_path / "runtime/state.json"
    first = DesktopState(instance_id="first", pid=1, port=8000, status="starting")
    write_state(path, first)
    assert json.loads(path.read_text())["status"] == "starting"
    second = first.model_copy(update={"instance_id": "second", "status": "ready"})
    write_state(path, second)
    assert not write_state(path, first, expected_instance="first")
    assert json.loads(path.read_text())["instance_id"] == "second"
    assert not list(path.parent.glob("*.tmp"))


def test_startup_failure_publishes_safe_error_and_releases_lock(tmp_path):
    config = Settings(data_dir=tmp_path / "data")
    path = tmp_path / "runtime/desktop.json"
    with pytest.raises(FileNotFoundError):
        run_desktop(config, path, tmp_path / "missing frontend")
    state = json.loads(path.read_text(encoding="utf-8"))
    assert state["status"] == "failed"
    assert state["port"] is None
    assert "前端页面文件缺失" in state["error"]
    assert str(tmp_path) not in state["error"]
    with acquire_instance_lock(config.data_dir) as lock:
        assert lock is not None


def test_serve_and_maintenance_refuse_active_desktop_data_lock(tmp_path):
    import os

    env = {**os.environ, "EEG_DATA_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    with acquire_instance_lock(tmp_path):
        for command in [
            [sys.executable, "-m", "eeg_backend.cli", "serve", "--port", "18999"],
            [sys.executable, "-m", "eeg_backend.cli", "init-db"],
            [sys.executable, "scripts/seed_admin.py"],
        ]:
            result = subprocess.run(
                command, env=env, capture_output=True, text=True, timeout=10, encoding="utf-8"
            )
            assert result.returncode != 0
            assert "数据目录已被其他服务" in result.stderr
            assert not (tmp_path / "app.sqlite3").exists()
