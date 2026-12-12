"""Persist pause timing and reserve the acquisition slot during pauses."""

import sqlalchemy as sa
from alembic import op

revision = "0027_acquisition_pause"
down_revision = "0026_firmware_pairing"
branch_labels = None
depends_on = None

OLD_STATES = ("preparing", "ready", "recording", "stopping")
NEW_STATES = (*OLD_STATES, "pausing", "paused", "resuming")
TERMINAL_STATES = ("completed", "cancelled", "failed", "interrupted")


def replace_active_index(states):
    op.drop_index("uq_acquisition_active_slot", table_name="acquisition_sessions")
    op.create_index(
        "uq_acquisition_active_slot", "acquisition_sessions", ["active_slot"],
        unique=True, sqlite_where=sa.text(f"state IN {states!r}"),
    )


def replace_state_triggers(states, *, pause_timing=False):
    for event in ("INSERT", "UPDATE"):
        name = f"ck_acquisition_sessions_{event.lower()}"
        op.execute(f"DROP TRIGGER {name}")
        checks = " AND NEW.paused_seconds >= 0 AND NEW.pause_revision >= 0" if pause_timing else ""
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {event} ON acquisition_sessions "
            f"WHEN NOT (NEW.state IN {(*states, *TERMINAL_STATES)!r} "
            f"AND NEW.sample_count >= 0 AND NEW.active_slot = 1{checks}) "
            "BEGIN SELECT RAISE(ABORT, 'invalid acquisition_sessions values'); END"
        )


def upgrade():
    op.add_column("acquisition_sessions", sa.Column("paused_at", sa.Float(), nullable=True))
    op.add_column(
        "acquisition_sessions",
        sa.Column("paused_seconds", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "acquisition_sessions",
        sa.Column("pause_revision", sa.Integer(), nullable=False, server_default="0"),
    )
    replace_active_index(NEW_STATES)
    replace_state_triggers(NEW_STATES, pause_timing=True)


def downgrade():
    op.execute(
        "UPDATE acquisition_sessions SET state = 'recording' "
        "WHERE state IN ('pausing','paused','resuming')"
    )
    replace_active_index(OLD_STATES)
    replace_state_triggers(OLD_STATES)
    for name in ("pause_revision", "paused_seconds", "paused_at"):
        op.drop_column("acquisition_sessions", name)
