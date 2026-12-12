"""Add account roles and installation state."""

import sqlalchemy as sa
from alembic import context, op

revision = "0009_account_management"
down_revision = "0008_remove_work_schemes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users", sa.Column("role", sa.String(16), nullable=False, server_default="doctor")
    )
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute("UPDATE users SET role = 'admin' WHERE username = 'admin'")
    op.create_table(
        "installation_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("initialized", sa.Boolean(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_installation_singleton"),
    )
    op.create_table(
        "account_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("target", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
    )
    fresh = context.config.attributes.get("fresh_database", False)
    op.execute(
        sa.text("INSERT INTO installation_state (id, initialized) VALUES (1, :value)").bindparams(
            value=not fresh
        )
    )


def downgrade():
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM acquisition_sessions)")
    ) or connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM examinations WHERE device_id IS NOT NULL)")
    ):
        raise RuntimeError("无法恢复已删除的工作方案；请从升级前备份恢复")
    op.drop_table("account_audit")
    op.drop_table("installation_state")
    op.drop_column("users", "must_change_password")
    op.drop_column("users", "role")
