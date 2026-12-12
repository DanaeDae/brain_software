"""State transitions applied by the acquisition manager under its existing transactions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from eeg_backend.domain.acquisition import ACTIVE_STATES, AcquisitionError, SessionView

if TYPE_CHECKING:
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession

PAUSE_FAILURE_ACTIONS = {"pause_failed": "暂停", "resume_failed": "继续"}


@dataclass(frozen=True)
class PauseTransition:
    command: str
    source: str
    pending: str
    target: str
    wait_states: frozenset[str]

    def intent(self, state: str) -> Literal["done", "send", "wait"]:
        if state == self.target:
            return "done"
        if state == self.source:
            return "send"
        if state == self.pending:
            return "wait"
        raise AcquisitionError("invalid_state", "当前状态不能暂停或继续采集")

    def start(self, row: AcquisitionSession) -> None:
        row.state = self.pending
        row.pause_revision += 1

    def acknowledge(self, row: AcquisitionSession, event: dict) -> None:
        row.paused_at = event.get("paused_at")
        row.paused_seconds += event.get("duration_seconds", 0)
        row.pause_revision += 1
        if row.state != "stopping":
            row.state = self.target

    def result(self, view: SessionView) -> SessionView:
        error = view.error or {}
        if error.get("code") in PAUSE_FAILURE_ACTIONS:
            raise AcquisitionError(error["code"], error["message"])
        return view


PAUSE = PauseTransition(
    "pause", "recording", "pausing", "paused", frozenset({"paused", "completed"}),
)
RESUME = PauseTransition(
    "resume", "paused", "resuming", "recording", frozenset({"recording", "completed", "stopping"}),
)


def request_stop(row: AcquisitionSession) -> bool:
    if row.state not in ACTIVE_STATES or row.state == "stopping":
        return False
    row.state = "stopping"
    return True


def apply_worker_state(
    row: AcquisitionSession,
    kind: str,
    *,
    timed_out_at: int | None,
    end_reason: str,
    cleanup_warning: dict | None,
    clock: Callable[[], float],
) -> None:
    if kind == "recording":
        # A stop request may have taken effect before the worker replied.
        if row.state != "stopping":
            row.state = kind
        return
    row.state = kind
    if kind == "cancelled":
        row.ended_at = int(clock())
        row.error = cleanup_warning
        return
    if timed_out_at is not None:
        row.ended_at = timed_out_at
        row.error = {"code": "read_timeout", "message": "未收到采集样本"}
    if action := PAUSE_FAILURE_ACTIONS.get(end_reason):
        row.error = {"code": end_reason, "message": f"采集盒未能{action}采集。"}


def fail_recording(
    row: AcquisitionSession,
    message: str,
    *,
    empty_timeout: bool,
    cleanup_warning: dict | None,
    clock: Callable[[], float],
) -> None:
    row.state = "failed"
    if empty_timeout:
        row.error = row.error or {"code": "read_timeout", "message": message}
        if cleanup_warning:
            row.error = {**row.error, "cleanup_warning": cleanup_warning["message"]}
    else:
        if cleanup_warning:
            message = f"{message} {cleanup_warning['message']}"
        row.error = {"code": "acquisition_failed", "message": message}
    if row.ended_at is None:
        row.ended_at = int(clock())


def complete_recording(
    row: AcquisitionSession,
    sample_count: int,
    *,
    cleanup_warning: dict | None,
    clock: Callable[[], float],
) -> None:
    row.state, row.sample_count = "completed", sample_count
    error_code = (row.error or {}).get("code")
    if error_code in PAUSE_FAILURE_ACTIONS:
        row.ended_at = int(clock())
        action = PAUSE_FAILURE_ACTIONS[error_code]
        row.error = {**row.error, "message": f"采集盒未能{action}采集，已保存此前的数据。"}
    elif error_code != "read_timeout":
        row.ended_at = int(clock())
        row.error = cleanup_warning
        return
    if cleanup_warning:
        row.error = {**row.error, "cleanup_warning": cleanup_warning["message"]}
