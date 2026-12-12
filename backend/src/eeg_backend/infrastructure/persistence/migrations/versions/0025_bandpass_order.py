"""Preserve the effective fourth-order setting of existing bandpass presets."""

import sqlalchemy as sa
from alembic import op

revision = "0025_bandpass_order"
down_revision = "0024_ab32_device_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "bandpass_presets",
        sa.Column(
            "bandpass_order", sa.Integer(),
            sa.CheckConstraint("bandpass_order IN (1, 2, 3, 4)", name="ck_bandpass_preset_order"),
            nullable=False, server_default=sa.text("4"),
        ),
    )


def downgrade():
    op.drop_column("bandpass_presets", "bandpass_order")
