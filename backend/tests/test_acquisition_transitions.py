import pytest

from eeg_backend.application.acquisition_transitions import PAUSE, RESUME
from eeg_backend.domain.acquisition import AcquisitionError
from eeg_backend.infrastructure.persistence.models import AcquisitionSession


@pytest.mark.parametrize(
    ("transition", "request_state", "acknowledgement", "paused_at", "seconds"),
    [
        (PAUSE, "pausing", {"paused_at": 120}, 120, 3.5),
        (RESUME, "resuming", {"duration_seconds": 2.5}, None, 6),
    ],
)
def test_duplicate_command_waits_and_late_acknowledgement_keeps_stopping(
    transition, request_state, acknowledgement, paused_at, seconds,
):
    assert transition.intent(request_state) == "wait"
    with pytest.raises(AcquisitionError) as error:
        transition.intent("stopping")
    assert (error.value.code, error.value.status) == ("invalid_state", 409)

    session = AcquisitionSession(
        state="stopping", paused_at=117, paused_seconds=3.5, pause_revision=4,
    )
    transition.acknowledge(session, acknowledgement)

    assert session.state == "stopping"
    assert session.paused_at == paused_at
    assert session.paused_seconds == seconds
    assert session.pause_revision == 5
