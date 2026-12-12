"""Finalize required examination identity constraints after legacy backfill."""

import sqlalchemy as sa
from alembic import op

revision = "0005_examination_identity_constraints"
down_revision = "0004_examination_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    invalid = connection.execute(
        sa.text(
            """
            SELECT id FROM examinations
            WHERE device_name IS NULL OR trim(device_name) = ''
               OR eeg_number IS NULL OR trim(eeg_number) = ''
            ORDER BY id
            """
        )
    ).scalars().all()
    if invalid:
        raise RuntimeError(
            "检查记录缺少设备名称或脑电图号，请先运行 backfill-examination-identity "
            f"补录记录 ID：{', '.join(str(value) for value in invalid)}"
        )
    duplicate = connection.execute(
        sa.text(
            """
            SELECT eeg_number FROM examinations
            GROUP BY eeg_number HAVING count(*) > 1
            ORDER BY eeg_number LIMIT 1
            """
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise RuntimeError(f"脑电图号重复，无法建立唯一约束：{duplicate}")

    with op.batch_alter_table("examinations", recreate="always") as batch_op:
        batch_op.alter_column("device_name", existing_type=sa.String(128), nullable=False)
        batch_op.alter_column("eeg_number", existing_type=sa.String(64), nullable=False)
        batch_op.create_check_constraint(
            "ck_examinations_recorded_at_nonnegative", "recorded_at >= 0"
        )
        batch_op.create_check_constraint(
            "ck_examinations_duration_positive", "duration_seconds > 0"
        )
        batch_op.create_check_constraint(
            "ck_examinations_channel_nonnegative", "channel_count >= 0"
        )
        batch_op.create_check_constraint(
            "ck_examinations_sample_rate_positive", "sample_rate > 0"
        )
        batch_op.create_check_constraint(
            "ck_examinations_size_nonnegative", "size_bytes >= 0"
        )
    op.create_index(
        "uq_examinations_eeg_number", "examinations", ["eeg_number"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_examinations_eeg_number", table_name="examinations")
    with op.batch_alter_table("examinations", recreate="always") as batch_op:
        batch_op.alter_column("eeg_number", existing_type=sa.String(64), nullable=True)
        batch_op.alter_column("device_name", existing_type=sa.String(128), nullable=True)
