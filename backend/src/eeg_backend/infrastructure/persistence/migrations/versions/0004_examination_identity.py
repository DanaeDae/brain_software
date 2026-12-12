"""Stage required examination identity fields for legacy backfill."""

import sqlalchemy as sa
from alembic import op

revision = "0004_examination_identity"
down_revision = "0003_institution"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("examinations", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("device_name", sa.String(128), nullable=True))
        batch_op.add_column(sa.Column("eeg_number", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("examinations", recreate="always") as batch_op:
        batch_op.drop_column("eeg_number")
        batch_op.drop_column("device_name")
