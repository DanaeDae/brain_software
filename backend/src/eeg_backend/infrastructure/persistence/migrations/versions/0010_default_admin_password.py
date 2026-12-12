"""Require a password change for existing administrators using the factory password."""

import sqlalchemy as sa
from alembic import op
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

revision = "0010_default_admin_password"
down_revision = "0009_account_management"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    row = connection.execute(
        sa.text(
            "SELECT id, password_hash, must_change_password FROM users "
            "WHERE username = 'admin' AND role = 'admin'"
        )
    ).first()
    if not row:
        return
    try:
        is_default = PasswordHash.recommended().verify("admin", row.password_hash)
    except (UnknownHashError, ValueError):
        return
    if is_default and not row.must_change_password:
        connection.execute(
            sa.text(
                "UPDATE users SET must_change_password = 1 WHERE id = :id AND password_hash = :hash"
            ),
            {"id": row.id, "hash": row.password_hash},
        )
        connection.execute(sa.text("DELETE FROM sessions WHERE user_id = :id"), {"id": row.id})


def downgrade():
    # Password changes and session invalidations must never be reversed.
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM acquisition_sessions)")
    ) or connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM examinations WHERE device_id IS NOT NULL)")
    ):
        raise RuntimeError("无法恢复已删除的工作方案；请从升级前备份恢复")
