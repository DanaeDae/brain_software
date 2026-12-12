"""Single-worker HTTP entrypoint serving both built Vue assets and the API."""
import argparse
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from uuid import uuid4

import uvicorn
from eeg_backend.main import create_app
from eeg_backend.runtime.desktop import acquire_instance_lock
from eeg_backend.runtime.diagnostic_build import runtime_build_identity
from eeg_backend.runtime.diagnostics import DiagnosticWriter, elapsed_ms
from eeg_backend.runtime.release import ReleaseInfoError, read_release_info
from eeg_backend.runtime.settings import Settings


class DiagnosticServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, finish_diagnostics: Callable[[], None]):
        super().__init__(config)
        self.finish_diagnostics = finish_diagnostics

    async def shutdown(self, sockets=None):
        try:
            await super().shutdown(sockets)
        finally:
            # Uvicorn re-emits SIGTERM after shutdown. Drain before it restores the signal handler.
            self.finish_diagnostics()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    settings = Settings()
    lock = acquire_instance_lock(settings.database_path.parent)
    if lock is None:
        raise SystemExit('数据目录正在使用中')
    root = Path(__file__).resolve().parents[2]
    started = monotonic()
    writer = None

    def finish_diagnostics():
        nonlocal writer
        current, writer = writer, None
        if current is not None:
            current.record("backend_shutdown")
            current.close()

    try:
        try:
            version = read_release_info().product_version
        except ReleaseInfoError:
            version = "0.0.0"
        writer = DiagnosticWriter(
            settings.database_path.parent / "logs", uuid4().hex, version,
            build=runtime_build_identity(allow_source_archive=False),
        )
        writer.record("backend_starting")
        app = create_app(
            settings, frontend_dir=root / 'frontend/dist', diagnostic_writer=writer,
            health_timing_started=started,
        )
        server = DiagnosticServer(uvicorn.Config(
            app, host='127.0.0.1', port=args.port, workers=1, proxy_headers=True,
            forwarded_allow_ips='127.0.0.1',
        ), finish_diagnostics)
        server.run()
        if not server.started:
            raise SystemExit(3)
    except (Exception, SystemExit):
        if writer is not None:
            writer.record("backend_start_failed", stage="server", elapsed_ms=elapsed_ms(started))
        raise
    finally:
        try:
            finish_diagnostics()
        finally:
            lock.close()


if __name__ == '__main__':
    main()
