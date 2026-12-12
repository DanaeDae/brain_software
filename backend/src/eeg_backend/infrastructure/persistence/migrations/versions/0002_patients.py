"""Patient archive, stable daily numbering and examination file index."""

import sqlalchemy as sa
from alembic import op

revision = "0002_patients"
down_revision = "0001_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patient_sequences",
        sa.Column("day", sa.String(8), primary_key=True),
        sa.Column("next_value", sa.Integer(), nullable=False),
    )
    op.create_table(
        "patients",
        sa.Column("id", sa.String(12), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=False),
        sa.Column("sex", sa.String(10), nullable=False),
        sa.Column("disease_type", sa.String(100), nullable=False),
        sa.Column("onset_date", sa.Date(), nullable=True),
        sa.Column("clinical_notes", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.Integer(), nullable=True),
    )
    op.create_index(
        "uq_patients_active_name",
        "patients",
        ["name"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_patients_created_at", "patients", ["created_at"])
    op.create_table(
        "examinations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.String(12), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("recorded_at", sa.Integer(), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("channel_count", sa.Integer(), nullable=False),
        sa.Column("sample_rate", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.Integer(), nullable=True),
    )
    op.create_index("ix_examinations_patient_id", "examinations", ["patient_id"])


def downgrade() -> None:
    op.drop_table("examinations")
    op.drop_table("patients")
    op.drop_table("patient_sequences")
