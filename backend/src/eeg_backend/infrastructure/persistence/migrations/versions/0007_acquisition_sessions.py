"""Acquisition ownership, idempotency and completed-record origin."""

import sqlalchemy as sa
from alembic import op

revision = "0007_acquisition_sessions"
down_revision = "0006_examination_configuration"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "acquisition_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("patient_id", sa.String(32), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("devices.id"), nullable=False),
        sa.Column("work_scheme_id", sa.Integer(), sa.ForeignKey("work_schemes.id"), nullable=False),
        sa.Column("request_key", sa.String(36), nullable=False),
        sa.Column("active_slot", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("descriptor", sa.JSON(), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=True),
        sa.Column("error", sa.JSON(), nullable=True),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.Integer(), nullable=True),
        sa.Column("ended_at", sa.Integer(), nullable=True),
    )
    op.create_index(
        "uq_acquisition_active_slot",
        "acquisition_sessions",
        ["active_slot"],
        unique=True,
        sqlite_where=sa.text("state IN ('preparing','ready','recording','stopping')"),
    )
    op.create_index(
        "uq_acquisition_request", "acquisition_sessions", ["owner_id", "request_key"], unique=True
    )
    with op.batch_alter_table("examinations") as batch:
        batch.add_column(sa.Column("acquisition_session_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column("source_type", sa.String(16), nullable=False, server_default="legacy")
        )
        batch.create_foreign_key(
            "fk_examinations_acquisition",
            "acquisition_sessions",
            ["acquisition_session_id"],
            ["id"],
        )
        batch.create_unique_constraint("uq_examinations_acquisition", ["acquisition_session_id"])


def downgrade():
    with op.batch_alter_table("examinations") as batch:
        batch.drop_constraint("uq_examinations_acquisition", type_="unique")
        batch.drop_constraint("fk_examinations_acquisition", type_="foreignkey")
        batch.drop_column("source_type")
        batch.drop_column("acquisition_session_id")
    op.drop_table("acquisition_sessions")
