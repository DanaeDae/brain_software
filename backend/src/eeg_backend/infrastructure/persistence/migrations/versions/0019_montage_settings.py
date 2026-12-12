"""Persist named channel-to-electrode configurations."""

import sqlalchemy as sa
from alembic import op

revision = "0019_montage_settings"
down_revision = "0018_patient_encryption"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "montage_schemes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("channel_count", sa.Integer(), nullable=False),
        sa.Column("reference_mode", sa.String(8), nullable=False),
        sa.Column("custom_reference", sa.String(100), nullable=True),
        sa.Column("electrodes", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("channel_count IN (8, 16, 32)", name="ck_montage_channel_count"),
        sa.CheckConstraint("version >= 1", name="ck_montage_version"),
    )


def downgrade():
    op.drop_table("montage_schemes")
