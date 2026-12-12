"""Coordinate graceful shutdown over the Electron child process's private stdio."""

import json
import sys
from collections.abc import Callable, Iterator
from time import sleep
from typing import BinaryIO, TextIO

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from eeg_backend.application.acquisition import AcquisitionManager
from eeg_backend.domain.acquisition import ACTIVE_STATES, AcquisitionError
from eeg_backend.infrastructure.persistence.models import AcquisitionSession

ACQUISITION_TASKS = {
    "preparing": "preparing", "ready": "preparing", "paused": "paused", "stopping": "saving",
}
MAX_COMMAND_BYTES = 512


class DesktopShutdown:
    def __init__(
        self, acquisition: AcquisitionManager, *,
        background_tasks: Callable[[], list[str]], close: Callable[[], None],
    ):
        self.acquisition = acquisition
        self.background_tasks = background_tasks
        self.close = close
        self.saving_session: str | None = None
        self.ready = False

    def prepare(self) -> dict:
        acquisition = self.acquisition
        # Serialize the exit decision with acquisition and device operation admission.
        with acquisition.lock:
            self.ready = False
            acquisition.desktop_exit_pending = True
            tasks = self.background_tasks()
            if acquisition.handles:
                with Session(acquisition.engine) as db:
                    active = db.execute(select(
                        AcquisitionSession.id,
                        AcquisitionSession.state,
                    ).where(
                        AcquisitionSession.id.in_(list(acquisition.handles)),
                        AcquisitionSession.state.in_(ACTIVE_STATES),
                    )).one_or_none()
                if active is not None:
                    self.saving_session = active.id
                    tasks.insert(0, ACQUISITION_TASKS.get(active.state, "recording"))
                else:
                    # The handle stays live until the monitor releases the device.
                    tasks.insert(0, "saving")
            if tasks:
                return {"state": "busy", "tasks": tasks}
            if self.saving_session is not None:
                with Session(acquisition.engine) as db:
                    state = db.scalar(select(AcquisitionSession.state).where(
                        AcquisitionSession.id == self.saving_session,
                    ))
                if state not in {"completed", "cancelled"}:
                    self.cancel()
                    return {"state": "save_failed"}
            self.ready = True
            return {"state": "ready"}

    def cancel(self) -> None:
        with self.acquisition.lock:
            self.acquisition.desktop_exit_pending = False
            self.saving_session = None
            self.ready = False

    def commit(self) -> bool:
        if not self.ready:
            return False
        self.close()
        return True


def _command_lines(stdin: BinaryIO) -> Iterator[bytes]:
    if sys.platform == "win32":
        from _winapi import FILE_TYPE_PIPE, GetFileType, PeekNamedPipe
        from msvcrt import get_osfhandle

        handle = get_osfhandle(stdin.fileno())
        if GetFileType(handle) == FILE_TYPE_PIPE:
            # A pending read on Windows stdin can block native libraries that inspect it.
            # Consume only bytes already in the pipe, even when a command arrives in fragments.
            line = bytearray()
            while len(line) < MAX_COMMAND_BYTES:
                available, _, _ = PeekNamedPipe(handle, MAX_COMMAND_BYTES - len(line))
                if not available:
                    sleep(0.05)
                    continue
                end = available.find(b"\n") + 1
                chunk = stdin.read(end or len(available))
                if not chunk:
                    return
                line.extend(chunk)
                if line.endswith(b"\n"):
                    yield bytes(line)
                    line.clear()
            return

    while line := stdin.readline(MAX_COMMAND_BYTES):
        yield line


def serve_shutdown_commands(stdin: BinaryIO, stdout: TextIO, shutdown: DesktopShutdown) -> None:
    committed = False
    try:
        for line in _command_lines(stdin):
            if not line.endswith(b"\n"):
                break
            try:
                message = json.loads(line)
            except (UnicodeError, ValueError):
                continue
            if not isinstance(message, dict):
                continue
            action = message.get("action")
            if action == "commit":
                committed = shutdown.commit()
                if committed:
                    return
            elif action == "cancel":
                shutdown.cancel()
            elif action == "prepare" and type(message.get("id")) is int:
                try:
                    result = shutdown.prepare()
                except (SQLAlchemyError, AcquisitionError):
                    result = {"state": "unavailable"}
                print(json.dumps({"id": message["id"], **result}), file=stdout, flush=True)
    except OSError:
        # The parent pipe can close while reading a command or writing its response.
        pass
    finally:
        if not committed:
            shutdown.cancel()
