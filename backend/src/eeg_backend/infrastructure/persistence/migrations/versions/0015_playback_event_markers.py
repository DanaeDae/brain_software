"""Shared event definitions and examination marker snapshots."""

from time import time
from uuid import uuid4

from alembic import op
from sqlalchemy import inspect

from eeg_backend.infrastructure.persistence.models import EventDefinition, ExaminationEventMarker

revision = "0015_playback_event_markers"
down_revision = "0014_integration_global_tokens"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    exists = inspect(bind).has_table("event_definitions")
    EventDefinition.__table__.create(bind, checkfirst=True)
    ExaminationEventMarker.__table__.create(bind, checkfirst=True)
    if exists:
        return
    for name, code, color in [
        ("眨眼", "BLINK", "#0071E3"),
        ("注视", "FIXATION", "#256B45"),
        ("按键", "BUTTON", "#875500"),
    ]:
        bind.execute(
            EventDefinition.__table__.insert().values(
                event_uid=str(uuid4()),
                name=name,
                code=code,
                color=color,
                type="preset",
                created_at=int(time()),
                version=1,
            )
        )


def downgrade():
    ExaminationEventMarker.__table__.drop(op.get_bind())
    EventDefinition.__table__.drop(op.get_bind())
