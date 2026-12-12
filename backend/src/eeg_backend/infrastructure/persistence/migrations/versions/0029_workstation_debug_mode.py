"""Retire pre-login tickets and start the workstation switch in the off state."""

import sqlalchemy as sa
from alembic import op

revision = "0029_workstation_debug_mode"
down_revision = "0028_advanced_access"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("advanced_access_tickets")
    op.execute("UPDATE sessions SET advanced_access = 0 WHERE advanced_access <> 0")


def downgrade():
    op.create_table(
        "advanced_access_tickets",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("admin_password_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index(
        "ix_advanced_access_tickets_expires_at", "advanced_access_tickets", ["expires_at"],
    )
