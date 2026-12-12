import asyncio
import hashlib
import json
import os
import socket
import sqlite3
import ssl
import subprocess
import sys
from contextlib import ExitStack
from queue import Queue
from threading import Event, Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_acquisition_sessions import prepare_ready, setup  # noqa: F401

from eeg_backend.domain.acquisition import AcquisitionError


@pytest.mark.parametrize("shutdown_case", [
    "idle",
    pytest.param(
        "stalled_listener",
        marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop"),
    ),
    pytest.param(
        "tls_handshake",
        marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop TLS"),
    ),
    pytest.param(
        "tls_close",
        marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop TLS"),
    ),
])
def test_desktop_backend_can_quit_while_the_idle_database_is_locked(tmp_path, shutdown_case):
    data = tmp_path / "data"
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<html>login</html>", encoding="utf-8")
    entrypoint = ["-m", "eeg_backend.cli"]
    if shutdown_case == "stalled_listener":
        # Recreate a listener that never finishes closing, using the real Uvicorn shutdown path.
        entrypoint = ["-c", """
import asyncio
import uvicorn
from eeg_backend.cli import main

startup = uvicorn.Server.startup

async def wait_closed():
    await asyncio.Future()

async def start_with_stalled_listener(self, sockets=None):
    await startup(self, sockets=sockets)
    self.servers[0].wait_closed = wait_closed

uvicorn.Server.startup = start_with_stalled_listener
main()
"""]
    command = [
        sys.executable, *entrypoint, "desktop-serve", "--tls", "--parent-stdio",
        "--port", "8000", "--runtime-file", str(data / "runtime" / "desktop.json"),
        "--frontend-dir", str(frontend),
    ]
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        env={**os.environ, "EEG_DATA_DIR": str(data), "PYTHONUTF8": "1"},
    ) as backend:
        responses = Queue()

        def read_responses():
            for line in backend.stdout:
                responses.put(json.loads(line))
            responses.put(None)

        Thread(target=read_responses, daemon=True).start()
        try:
            identity = responses.get(timeout=20)
            assert identity and identity["product"] == "aible-digital-eeg"
            with ExitStack() as stack:
                if shutdown_case in {"tls_handshake", "tls_close"}:
                    peer = stack.enter_context(
                        socket.create_connection(("127.0.0.1", identity["port"]), timeout=3),
                    )
                    if shutdown_case == "tls_close":
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                        context.check_hostname = False
                        context.verify_mode = ssl.CERT_NONE
                        peer = stack.enter_context(
                            context.wrap_socket(peer, server_hostname="127.0.0.1"),
                        )
                        cert = peer.getpeercert(binary_form=True)
                        assert hashlib.sha256(cert).hexdigest() == identity["tls_fingerprint"]
                    # Keep the socket open and do not send a ClientHello or respond to close_notify.
                database = stack.enter_context(sqlite3.connect(data / "app.sqlite3"))
                database.execute("BEGIN EXCLUSIVE")
                backend.stdin.write('{"action":"prepare","id":1}\n')
                backend.stdin.flush()
                assert responses.get(timeout=3) == {"id": 1, "state": "ready"}
                backend.stdin.write('{"action":"commit"}\n')
                backend.stdin.flush()
                if shutdown_case in {"tls_handshake", "tls_close"}:
                    peer.settimeout(1)
                    assert peer.recv(1) == b""
                assert backend.wait(timeout=4) == 0
        finally:
            if backend.poll() is None:
                backend.kill()


def test_connection_drain_protects_active_requests_and_pending_response_bytes():
    from uvicorn import Config

    from eeg_backend.runtime import desktop_tls

    def transport(*, tls_bytes=0, socket_bytes=0):
        tls = Mock()
        socket_transport = Mock()
        tls.get_write_buffer_size.return_value = tls_bytes
        socket_transport.get_write_buffer_size.return_value = socket_bytes
        tls._ssl_protocol = SimpleNamespace(_transport=socket_transport)
        return tls

    async def exercise():
        server = desktop_tls.WindowsDesktopTLSServer(Config(app=None))
        idle = transport()
        tls_pending = transport(tls_bytes=1)
        socket_pending = transport(socket_bytes=1)
        idle_closed = asyncio.Event()
        idle.abort.side_effect = idle_closed.set
        asyncio.get_running_loop().server_tls_transports = {idle, tls_pending, socket_pending}
        release = asyncio.Event()
        request = asyncio.create_task(release.wait())
        server.server_state.tasks.add(request)
        request.add_done_callback(server.server_state.tasks.discard)
        drain = asyncio.create_task(server._wait_tasks_to_complete())
        try:
            await asyncio.sleep(0)
            assert not request.done()
            idle.abort.assert_not_called()
            release.set()
            await asyncio.wait_for(idle_closed.wait(), timeout=1)
            assert request.result() is True
            tls_pending.abort.assert_not_called()
            socket_pending.abort.assert_not_called()
            assert not drain.done()
        finally:
            release.set()
            tls_pending.get_write_buffer_size.return_value = 0
            socket_pending._ssl_protocol._transport.get_write_buffer_size.return_value = 0
            await asyncio.wait_for(drain, timeout=1)
        tls_pending.abort.assert_called_once()
        socket_pending.abort.assert_called_once()

    asyncio.run(exercise())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop pipe")
def test_shutdown_pipe_allows_cold_scipy_import_and_fragmented_commands():
    program = """
import sys
from threading import Event, Lock, Thread
from time import sleep
from types import SimpleNamespace

from eeg_backend.runtime.desktop_shutdown import DesktopShutdown, serve_shutdown_commands

closed = Event()
acquisition = SimpleNamespace(lock=Lock(), handles={}, desktop_exit_pending=False)
shutdown = DesktopShutdown(acquisition, background_tasks=lambda: [], close=closed.set)
Thread(target=serve_shutdown_commands, args=(sys.stdin.buffer.raw, sys.stdout, shutdown),
       daemon=True).start()
# Let the reader reach the incomplete command before the native library inspects stdin.
sleep(0.2)
from scipy.linalg import _fblas
print('imported', flush=True)
sys.exit(0 if closed.wait(10) else 1)
"""
    with subprocess.Popen(
        [sys.executable, "-c", program], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
    ) as backend:
        responses = Queue()

        def read_responses():
            for line in backend.stdout:
                responses.put(line.rstrip("\n"))

        Thread(target=read_responses, daemon=True).start()
        try:
            backend.stdin.write('{"action":"pre')
            backend.stdin.flush()
            assert responses.get(timeout=15) == "imported"
            backend.stdin.write('pare","id":1}\n{"action":"commit"}\n')
            backend.stdin.flush()
            assert json.loads(responses.get(timeout=3)) == {"id": 1, "state": "ready"}
            assert backend.wait(timeout=4) == 0
        finally:
            if backend.poll() is None:
                backend.kill()


def test_desktop_exit_waits_for_an_ongoing_record_without_stopping_it(setup, monkeypatch):  # noqa: F811
    from eeg_backend.runtime.desktop_shutdown import DesktopShutdown

    manager, request, _, settings = setup
    closed = []
    saving, allow_save = Event(), Event()
    complete = manager._complete

    def wait_to_save(*args, **kwargs):
        saving.set()
        if not allow_save.wait(10):
            raise TimeoutError("test did not release record save")
        return complete(*args, **kwargs)

    monkeypatch.setattr(manager, "_complete", wait_to_save)
    shutdown = DesktopShutdown(manager, background_tasks=lambda: [], close=lambda: closed.append(1))
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    sleep(0.2)
    assert shutdown.prepare() == {"state": "busy", "tasks": ["recording"]}
    assert not shutdown.commit()
    manager.set_paused(1, session.id, paused=True)

    assert shutdown.prepare() == {"state": "busy", "tasks": ["paused"]}
    assert manager.get(1, session.id).state == "paused"
    assert not shutdown.commit()
    try:
        manager.stop(1, session.id)
        assert saving.wait(5)
        assert shutdown.prepare() == {"state": "busy", "tasks": ["saving"]}
        assert not shutdown.commit()
    finally:
        allow_save.set()

    deadline = monotonic() + 10
    while monotonic() < deadline and shutdown.prepare()["state"] == "busy":
        sleep(0.025)
    saved = manager.get(1, session.id)
    assert saved.state == "completed" and saved.sample_count > 0
    assert (settings.data_dir / "records" / session.id).is_dir()
    assert not closed
    assert shutdown.commit()
    assert closed == [1]


def test_cancelling_exit_while_firmware_is_active_allows_new_work_again(setup):  # noqa: F811
    from eeg_backend.runtime.desktop_shutdown import DesktopShutdown

    manager, request, _, _ = setup
    shutdown = DesktopShutdown(
        manager, background_tasks=lambda: ["firmware", "export"], close=lambda: None,
    )
    assert shutdown.prepare() == {"state": "busy", "tasks": ["firmware", "export"]}
    with pytest.raises(AcquisitionError) as error:
        manager.prepare(1, request)
    assert error.value.code == "desktop_shutting_down"
    assert not shutdown.commit()
    shutdown.cancel()
    assert prepare_ready(manager, request).state == "ready"


def test_desktop_exit_stays_open_if_saving_the_record_fails(setup, monkeypatch):  # noqa: F811
    from eeg_backend.runtime.desktop_shutdown import DesktopShutdown

    manager, request, _, _ = setup

    def fail_save(*_args):
        raise OSError("simulated write failure")

    monkeypatch.setattr(manager, "_complete", fail_save)
    shutdown = DesktopShutdown(manager, background_tasks=lambda: [], close=lambda: None)
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    sleep(0.2)
    assert shutdown.prepare()["state"] == "busy"
    manager.stop(1, session.id)

    deadline = monotonic() + 10
    while (result := shutdown.prepare())["state"] == "busy" and monotonic() < deadline:
        sleep(0.025)
    assert result == {"state": "save_failed"}
    assert not shutdown.commit()
