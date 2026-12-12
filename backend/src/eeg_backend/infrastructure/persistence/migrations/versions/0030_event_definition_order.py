"""Preserve the event library order and append new definitions in creation order."""

import sqlalchemy as sa
from alembic import op

revision = "0030_event_definition_order"
down_revision = "0029_workstation_debug_mode"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("event_definitions")
    if not any(column["name"] == "sort_order" for column in columns):
        op.add_column(
            "event_definitions",
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        )
    op.execute("""
        WITH ordered AS MATERIALIZED (
            SELECT event_uid, ROW_NUMBER() OVER (ORDER BY created_at, event_uid) AS position
            FROM event_definitions
        )
        UPDATE event_definitions SET sort_order = (
            SELECT position FROM ordered WHERE ordered.event_uid = event_definitions.event_uid
        )
    """)


def downgrade():
    op.drop_column("event_definitions", "sort_order")
