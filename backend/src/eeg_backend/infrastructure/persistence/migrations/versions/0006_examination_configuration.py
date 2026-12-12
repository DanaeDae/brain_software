"""Device/scheme master data and immutable examination configuration references."""

import sqlalchemy as sa
from alembic import op

revision = "0006_examination_configuration"
down_revision = "0005_examination_identity_constraints"
branch_labels = None
depends_on = None

COUNTS = (
    "eeg_channel_count",
    "differential_channel_count",
    "external_channel_count",
    "eeg_group_count",
    "eeg_headbox_count",
    "differential_headbox_count",
    "distributed_headbox_count",
)
COMPLETE = (
    "(device_id IS NULL AND work_scheme_id IS NULL AND device_snapshot IS"
    " NULL AND work_scheme_snapshot IS NULL) OR (device_id IS NOT NULL AN"
    "D work_scheme_id IS NOT NULL AND device_snapshot IS NOT NULL AND wor"
    "k_scheme_snapshot IS NOT NULL)"
)


def upgrade():
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("device_type", sa.String(128), nullable=False),
        sa.Column("serial_number", sa.String(128), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("channel_count", sa.Integer(), nullable=False),
        sa.Column("default_sample_rate", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.Integer(), nullable=False),
        sa.Column("disabled_at", sa.Integer(), nullable=True),
        sa.CheckConstraint("channel_count > 0", name="ck_devices_channels"),
        sa.CheckConstraint("default_sample_rate > 0", name="ck_devices_sample_rate"),
    )
    op.create_index(
        "uq_devices_serial",
        "devices",
        ["serial_number"],
        unique=True,
        sqlite_where=sa.text("serial_number IS NOT NULL"),
    )
    op.create_table(
        "work_schemes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in COUNTS),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.Integer(), nullable=False),
        sa.Column("disabled_at", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "disabled_at IS NULL OR is_default = 0", name="ck_work_schemes_active_default"
        ),
        sa.CheckConstraint(
            " AND ".join(f"{name} >= 0" for name in COUNTS), name="ck_work_schemes_counts"
        ),
    )
    op.create_index(
        "uq_work_schemes_default",
        "work_schemes",
        ["is_default"],
        unique=True,
        sqlite_where=sa.text("is_default = 1"),
    )
    with op.batch_alter_table("examinations", recreate="always") as batch:
        batch.add_column(sa.Column("device_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("work_scheme_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("device_snapshot", sa.JSON(none_as_null=True), nullable=True))
        batch.add_column(
            sa.Column("work_scheme_snapshot", sa.JSON(none_as_null=True), nullable=True)
        )
        batch.create_foreign_key(
            "fk_examinations_device", "devices", ["device_id"], ["id"], ondelete="RESTRICT"
        )
        batch.create_foreign_key(
            "fk_examinations_scheme",
            "work_schemes",
            ["work_scheme_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_check_constraint("ck_examinations_configuration_complete", COMPLETE)
        batch.create_index("ix_examinations_device_id", ["device_id"])
        batch.create_index("ix_examinations_work_scheme_id", ["work_scheme_id"])


def downgrade():
    with op.batch_alter_table("examinations", recreate="always") as batch:
        batch.drop_constraint("ck_examinations_configuration_complete", type_="check")
        batch.drop_constraint("fk_examinations_device", type_="foreignkey")
        batch.drop_constraint("fk_examinations_scheme", type_="foreignkey")
        batch.drop_index("ix_examinations_device_id")
        batch.drop_index("ix_examinations_work_scheme_id")
        for name in ("device_id", "work_scheme_id", "device_snapshot", "work_scheme_snapshot"):
            batch.drop_column(name)
    op.drop_table("work_schemes")
    op.drop_table("devices")
