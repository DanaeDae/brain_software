"""Remember the verified UDN of registered AB-32 devices."""

import sqlalchemy as sa
from alembic import op

revision = "0024_ab32_device_identity"
down_revision = "0023_bandpass_presets"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("devices", sa.Column("ab32_udn", sa.String(41), nullable=True))
    op.create_index(
        "uq_devices_ab32_udn", "devices", ["ab32_udn"], unique=True,
        sqlite_where=sa.text("ab32_udn IS NOT NULL"),
    )


def downgrade():
    op.drop_index("uq_devices_ab32_udn", table_name="devices")
    op.drop_column("devices", "ab32_udn")
