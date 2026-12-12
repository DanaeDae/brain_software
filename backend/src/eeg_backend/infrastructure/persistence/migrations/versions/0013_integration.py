"""Add default-off LAN integration and hashed application credentials."""

import sqlalchemy as sa
from alembic import op

revision = "0013_integration"
down_revision = "0012_unified_identities"
branch_labels = None
depends_on = None


def upgrade():
    # Replays from identity repair are non-destructive; never recreate credentials.
    tables = sa.inspect(op.get_bind()).get_table_names()
    if "integration_configuration" not in tables:
        op.create_table(
            "integration_configuration",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("enabled", sa.Boolean, nullable=False, server_default="0"),
            sa.CheckConstraint("id = 1", name="ck_integration_singleton"),
        )
    if "integration_clients" not in tables:
        op.create_table(
            "integration_clients",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("owner_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("token_hint", sa.String(16), nullable=False),
            sa.Column("generation", sa.Integer, nullable=False),
            sa.Column("active", sa.Boolean, nullable=False),
            sa.Column("created_at", sa.Integer, nullable=False),
            sa.Column("last_used_at", sa.Integer),
            sa.Column("expires_at", sa.Integer),
        )
        op.create_index("ix_integration_clients_owner_id", "integration_clients", ["owner_id"])
    if "integration_audit" not in tables:
        op.create_table(
            "integration_audit",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("created_at", sa.Integer, nullable=False),
            sa.Column("actor", sa.String(64), nullable=False),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("target", sa.String(64), nullable=False),
            sa.Column("result", sa.String(16), nullable=False),
        )
    op.execute(
        "INSERT INTO integration_configuration (id, enabled) SELECT 1, 0 "
        "WHERE NOT EXISTS (SELECT 1 FROM integration_configuration WHERE id = 1)"
    )


def downgrade():
    for name in ("integration_audit", "integration_clients", "integration_configuration"):
        op.drop_table(name)
