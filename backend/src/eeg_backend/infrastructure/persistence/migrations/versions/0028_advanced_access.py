"""Store one-time advanced access tickets and the resulting login setting."""

import sqlalchemy as sa
from alembic import op

revision = "0028_advanced_access"
down_revision = "0027_acquisition_pause"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "sessions", sa.Column("advanced_access", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_table(
        "advanced_access_tickets",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("admin_password_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index(
        "ix_advanced_access_tickets_expires_at", "advanced_access_tickets", ["expires_at"],
    )


def downgrade():
    op.drop_table("advanced_access_tickets")
    op.drop_column("sessions", "advanced_access")
