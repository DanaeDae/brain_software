"""Store shared bandpass presets on the local workstation."""

import sqlalchemy as sa
from alembic import op

revision = "0023_bandpass_presets"
down_revision = "0022_unique_event_colors"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "bandpass_presets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(40), nullable=False, unique=True),
        sa.Column("low_hz", sa.Float(), nullable=False),
        sa.Column("high_hz", sa.Float(), nullable=False),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 40", name="ck_bandpass_preset_name"),
        sa.CheckConstraint(
            "low_hz >= 0.01 AND high_hz <= 100 AND low_hz < high_hz",
            name="ck_bandpass_preset_frequencies",
        ),
    )


def downgrade():
    op.drop_table("bandpass_presets")
