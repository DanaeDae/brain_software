"""Singleton institution profile; existing clinical and authentication data unchanged."""

import sqlalchemy as sa
from alembic import op

revision = "0003_institution"
down_revision = "0002_patients"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = op.create_table(
        "institution_profile",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("institution_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("department_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("updated_at", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.CheckConstraint("id = 1", name="ck_institution_singleton"),
    )
    op.bulk_insert(table, [{"id": 1, "institution_name": "", "department_name": ""}])


def downgrade() -> None:
    op.drop_table("institution_profile")
