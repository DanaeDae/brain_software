"""Assign stable keys to positively identified legacy event presets."""

import sqlalchemy as sa
from alembic import op

revision = "0020_event_preset_keys"
down_revision = "0019_montage_settings"
branch_labels = None
depends_on = None

PRESETS = (
    ("blink", "眨眼", "BLINK", "#0071E3"),
    ("fixation", "注视", "FIXATION", "#256B45"),
    ("button", "按键", "BUTTON", "#875500"),
)


def upgrade():
    op.add_column("event_definitions", sa.Column("preset_key", sa.String(64), nullable=True))
    # Only the original row or its direct soft deletion can be identified by these values.
    # The aggregate leaves ambiguous matches alone.
    backfill = sa.text(
        """
        UPDATE event_definitions
        SET preset_key = :key
        WHERE event_uid = (
            SELECT MIN(event_uid)
            FROM event_definitions
            WHERE type = 'preset'
              AND name = :name AND code = :code AND color = :color
              AND created_by IS NULL AND updated_by IS NULL AND updated_at IS NULL
              AND (
                  (version = 1 AND deleted_at IS NULL AND deleted_by IS NULL)
                  OR (version = 2 AND deleted_at IS NOT NULL AND deleted_by IS NOT NULL)
              )
            HAVING COUNT(*) = 1
        )
        """
    )
    bind = op.get_bind()
    for key, name, code, color in PRESETS:
        bind.execute(backfill, {"key": key, "name": name, "code": code, "color": color})
    op.create_index(
        "uq_event_definitions_preset_key", "event_definitions", ["preset_key"], unique=True
    )


def downgrade():
    op.drop_index("uq_event_definitions_preset_key", table_name="event_definitions")
    op.drop_column("event_definitions", "preset_key")
