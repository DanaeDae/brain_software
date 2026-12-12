"""Local shared screen calibrations and acquisition box settings."""

import sqlalchemy as sa
from alembic import op

revision = "0016_local_settings"
down_revision = "0015_playback_event_markers"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    # ADD COLUMN preserves incoming references and historical device snapshots.
    if "connection_port" not in {column["name"] for column in inspector.get_columns("devices")}:
        op.add_column(
            "devices",
            sa.Column(
                "connection_port",
                sa.Integer(),
                sa.CheckConstraint(
                    "connection_port IS NULL OR connection_port BETWEEN 1 AND 65535",
                    name="ck_devices_connection_port",
                ),
                nullable=True,
            ),
        )
    if not inspector.has_table("screen_calibrations"):
        op.create_table(
            "screen_calibrations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("context_key", sa.Text(), nullable=False, unique=True),
            sa.Column("horizontal_px_per_mm", sa.Float(), nullable=True),
            sa.Column("vertical_px_per_mm", sa.Float(), nullable=True),
            sa.Column("updated_at", sa.Integer(), nullable=False),
            sa.Column(
                "updated_by",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.CheckConstraint(
                "horizontal_px_per_mm IS NULL OR horizontal_px_per_mm BETWEEN "
                "(96.0/25.4*0.7) AND (96.0/25.4*4)",
                name="ck_screen_calibration_horizontal",
            ),
            sa.CheckConstraint(
                "vertical_px_per_mm IS NULL OR vertical_px_per_mm BETWEEN "
                "(96.0/25.4*0.7) AND (96.0/25.4*4)",
                name="ck_screen_calibration_vertical",
            ),
        )
    if not inspector.has_table("acquisition_box_settings"):
        op.create_table(
            "acquisition_box_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("search_ip", sa.String(45), nullable=True),
            sa.Column("search_port", sa.Integer(), nullable=True),
            sa.Column(
                "paired_device_id",
                sa.Integer(),
                sa.ForeignKey("devices.id", ondelete="RESTRICT"),
                nullable=True,
            ),
            sa.Column("paired_at", sa.Integer(), nullable=True),
            sa.Column("updated_at", sa.Integer(), nullable=True),
            sa.Column(
                "updated_by",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.CheckConstraint("id = 1", name="ck_acquisition_box_singleton"),
            sa.CheckConstraint(
                "search_port IS NULL OR search_port BETWEEN 1 AND 65535",
                name="ck_acquisition_box_port",
            ),
            sa.CheckConstraint(
                "(search_ip IS NULL AND search_port IS NULL) OR (search_ip IS NOT NULL "
                "AND search_port IS NOT NULL)",
                name="ck_acquisition_box_search_pair",
            ),
            sa.CheckConstraint(
                "(paired_device_id IS NULL AND paired_at IS NULL) OR (paired_device_id "
                "IS NOT NULL AND paired_at IS NOT NULL)",
                name="ck_acquisition_box_device_pair",
            ),
        )
    op.execute("INSERT INTO acquisition_box_settings(id) VALUES(1) ON CONFLICT(id) DO NOTHING")


def downgrade():
    op.drop_table("acquisition_box_settings")
    op.drop_table("screen_calibrations")
    op.drop_column("devices", "connection_port")
