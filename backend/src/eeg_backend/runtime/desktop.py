"""Own the database instance and reserve its actual loopback socket before serving."""

import asyncio
import errno
import json
import logging
import os
import socket
import sys
import time
import uuid
from pathlib import Path
from threading import Thread

from eeg_backend.application.bootstrap_accounts import BootstrapConfigError, initialize_accounts
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.desktop_state import DesktopState, write_state
from eeg_backend.runtime.diagnostics import IDENTIFIER, DiagnosticWriter
from eeg_backend.runtime.release import ReleaseInfoError, read_release_info
from eeg_backend.runtime.settings import Settings

logger = logging.getLogger(__name__)
WINDOWS_DESKTOP_CONNECTION_DRAIN_SECONDS = 5


def acquire_instance_lock(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    stream = (data_dir / ".desktop.lock").open("a+b")
    stream.seek(0, 2)
    if stream.tell() == 0:
        stream.write(b"0")
        stream.flush()
    stream.seek(0)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        stream.close()
        if error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
            return None
        raise
    return stream


def bind_loopback(preferred_port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", preferred_port))
        except OSError as error:
            if error.errno != errno.EADDRINUSE and getattr(error, "winerror", None) != 10048:
                raise
            listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        listener.set_inheritable(True)
        return listener
    except BaseException:
        listener.close()
        raise


def run_desktop(
    settings: Settings, runtime_file: Path, frontend_dir: Path, preferred_port: int = 8000,
    *, tls: bool = False, parent_stdio: bool = False,
) -> None:
    import uvicorn

    from eeg_backend.main import create_app
    from eeg_backend.runtime.desktop_shutdown import DesktopShutdown, serve_shutdown_commands
    from eeg_backend.runtime.diagnostic_build import runtime_build_identity
    from eeg_backend.runtime.diagnostics import elapsed_ms

    lock = acquire_instance_lock(settings.database_path.parent)
    if lock is None:
        print("本机服务已在启动或运行，请等待登录页连接。")
        return
    state = DesktopState(instance_id=uuid.uuid4().hex, pid=os.getpid(), status="starting")
    started = time.monotonic()
    run_id = os.environ.get("EEG_DIAGNOSTIC_RUN_ID", "")
    diagnostics = None
    if IDENTIFIER.fullmatch(run_id):
        try:
            version = read_release_info().product_version
        except ReleaseInfoError:
            version = "0.0.0"
        diagnostics = DiagnosticWriter(
            settings.database_path.parent / "logs", run_id, version,
            build=runtime_build_identity(),
        )
        diagnostics.record("backend_starting")
    listener = None
    stage = "frontend"
    failure_message = "服务启动失败，请查看 logs 文件夹并重试。"
    try:
        write_state(runtime_file, state)
        if not (frontend_dir / "index.html").is_file():
            failure_message = "前端页面文件缺失，请重新安装客户端。"
            raise FileNotFoundError(frontend_dir / "index.html")
        stage = "port"
        listener = bind_loopback(preferred_port)
        state.port = listener.getsockname()[1]
        write_state(runtime_file, state, expected_instance=state.instance_id)
        failure_message = "数据库初始化失败，请检查数据目录权限或联系维护人员。"
        stage = "database"
        initialize_database(settings)
        failure_message = "账号初始化失败，请检查数据库及数据目录权限。"
        stage = "accounts"
        try:
            initialize_accounts(settings)
        except BootstrapConfigError as error:
            failure_message = str(error)
            raise
        stage = "server"
        failure_message = "服务启动或运行失败，请查看 logs 文件夹并重试。"
        fingerprint = None

        def ready():
            state.status = "ready"
            write_state(runtime_file, state, expected_instance=state.instance_id)
            if fingerprint:
                # Electron trusts the identity from its child pipe, not the discovery file.
                print(json.dumps({
                    **state.identity(), "port": state.port, "tls_fingerprint": fingerprint,
                }), flush=True)
            if diagnostics:
                diagnostics.record("backend_ready", elapsed_ms=elapsed_ms(started))
            if parent_stdio:
                def close():
                    server.should_exit = True

                def background_tasks():
                    tasks = (
                        ("firmware", app.state.firmware.busy()),
                        ("impedance", app.state.acquisition.impedance_in_progress.is_set()),
                        ("export", app.state.exports.busy()),
                        ("report", app.state.spectral_reports.busy()),
                    )
                    return [name for name, active in tasks if active]

                shutdown = DesktopShutdown(
                    app.state.acquisition, background_tasks=background_tasks, close=close,
                )
                # Raw pipe reads do not hold a Python buffered-stream lock during interpreter exit.
                Thread(
                    target=serve_shutdown_commands,
                    args=(sys.stdin.buffer.raw, sys.stdout, shutdown),
                    name="desktop-shutdown", daemon=True,
                ).start()

        app = create_app(
            settings,
            desktop_context={
                **state.identity(), "port": state.port, "tls": tls, "runtime_file": runtime_file,
            },
            frontend_dir=frontend_dir,
            on_ready=ready,
            diagnostic_writer=diagnostics,
        )
        windows_desktop = parent_stdio and sys.platform == "win32"
        config = uvicorn.Config(
            app, host="127.0.0.1", port=state.port, access_log=diagnostics is None and not tls,
            proxy_headers=not tls,
            # Retain Uvicorn's grace period for active requests and pending writes.
            timeout_graceful_shutdown=(
                WINDOWS_DESKTOP_CONNECTION_DRAIN_SECONDS if windows_desktop else None
            ),
        )
        if tls:
            from eeg_backend.runtime.desktop_tls import load_desktop_tls

            fingerprint = load_desktop_tls(config)
        if tls and windows_desktop:
            from eeg_backend.runtime.desktop_tls import (
                WindowsDesktopTLSServer,
                make_windows_desktop_loop,
            )

            server = WindowsDesktopTLSServer(config)
            with asyncio.Runner(loop_factory=make_windows_desktop_loop) as runner:
                runner.run(server.serve(sockets=[listener]))
        else:
            server = uvicorn.Server(config)
            server.run(sockets=[listener])
        if not server.started:
            raise RuntimeError("ASGI server startup failed")
    except BaseException:
        if diagnostics:
            diagnostics.record("backend_start_failed", stage=stage, elapsed_ms=elapsed_ms(started))
        state.status = "failed"
        state.error = failure_message
        try:
            write_state(runtime_file, state, expected_instance=state.instance_id)
        except OSError:
            logger.exception("无法写入后端运行状态，请检查目录权限")
        raise
    finally:
        if diagnostics:
            diagnostics.record("backend_shutdown")
            diagnostics.close()
        if state.status == "ready":
            state.status = "failed"
            state.error = "本地服务已停止，请重试连接。"
            try:
                write_state(runtime_file, state, expected_instance=state.instance_id)
            except OSError:
                logger.exception("无法更新停止状态")
        if listener is not None:
            listener.close()
        lock.close()
