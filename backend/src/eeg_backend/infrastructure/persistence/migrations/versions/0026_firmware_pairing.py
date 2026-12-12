"""Track which verified pairings still allow Wi-Fi firmware operations."""

import sqlalchemy as sa
from alembic import op

revision = "0026_firmware_pairing"
down_revision = "0025_bandpass_order"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "devices",
        sa.Column(
            "firmware_pairing_allowed", sa.Boolean(), nullable=False, server_default=sa.false(),
        ),
    )
    # Legacy profiles preserve the UDN after an explicit unpair. Only the
    # current pairing is known to be authorized at migration time.
    op.execute(
        "UPDATE devices SET firmware_pairing_allowed = 1 "
        "WHERE ab32_udn IS NOT NULL AND id = "
        "(SELECT paired_device_id FROM acquisition_box_settings WHERE id = 1)"
    )


def downgrade():
    op.drop_column("devices", "firmware_pairing_allowed")
