"""Retain legacy client metadata while removing account-scoped token grants."""

import sqlalchemy as sa
from alembic import op

revision = "0014_integration_global_tokens"
down_revision = "0013_integration"
branch_labels = None
depends_on = None

CONVENTION = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}
FOREIGN_KEY = "fk_integration_clients_owner_id_users"


def upgrade():
    columns = {
        column["name"]: column
        for column in sa.inspect(op.get_bind()).get_columns("integration_clients")
    }
    if not columns["owner_id"]["nullable"]:
        with op.batch_alter_table("integration_clients", naming_convention=CONVENTION) as batch:
            batch.alter_column("owner_id", existing_type=sa.Integer(), nullable=True)
            batch.drop_constraint(FOREIGN_KEY, type_="foreignkey")
            batch.create_foreign_key(
                FOREIGN_KEY, "users", ["owner_id"], ["id"], ondelete="SET NULL"
            )


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT count(*) FROM integration_clients WHERE owner_id IS NULL")
    ):
        raise RuntimeError("存在全局访问 Token，无法恢复账号授权；请先删除这些 Token")
    with op.batch_alter_table("integration_clients", naming_convention=CONVENTION) as batch:
        batch.drop_constraint(FOREIGN_KEY, type_="foreignkey")
        batch.create_foreign_key(FOREIGN_KEY, "users", ["owner_id"], ["id"])
        batch.alter_column("owner_id", existing_type=sa.Integer(), nullable=False)
