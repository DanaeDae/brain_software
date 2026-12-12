"""Keep real patient names separate from globally derived display names."""

import sqlalchemy as sa
from alembic import op

revision = "0017_patient_display_names"
down_revision = "0016_local_settings"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("patients")}
    if "display_name" not in columns:
        op.add_column(
            "patients", sa.Column("display_name", sa.String(80), nullable=False, server_default="")
        )
    op.execute("UPDATE patients SET display_name = name")
    op.execute("""
        WITH ranked AS (
            SELECT id, name,
                ROW_NUMBER() OVER (PARTITION BY name ORDER BY created_at, id) AS ordinal,
                COUNT(*) OVER (PARTITION BY name) AS total
            FROM patients WHERE deleted_at IS NULL
        )
        UPDATE patients SET display_name = (
            SELECT CASE WHEN total > 1 THEN name || ordinal ELSE name END
            FROM ranked WHERE ranked.id = patients.id
        ) WHERE deleted_at IS NULL
    """)


def downgrade():
    op.drop_column("patients", "display_name")
