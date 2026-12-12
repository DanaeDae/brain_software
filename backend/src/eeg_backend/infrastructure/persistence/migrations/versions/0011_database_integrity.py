"""Permit confirmed duplicate names and harden database boundaries."""

import sqlalchemy as sa
from alembic import op

revision = "0011_database_integrity"
down_revision = "0010_default_admin_password"
branch_labels = None
depends_on = None

CHECKS = {
    "users": (
        "NEW.role IN ('admin','doctor') AND NEW.is_active IN (0,1) "
        "AND NEW.must_change_password IN (0,1) AND NEW.failed_attempts >= 0 "
        "AND NEW.locked_until >= 0"
    ),
    "patients": "NEW.sex IN ('male','female','unknown')",
    "acquisition_sessions": (
        "NEW.state IN ('preparing','ready','recording','stopping',"
        "'completed','cancelled','failed','interrupted') "
        "AND NEW.sample_count >= 0 AND NEW.active_slot = 1"
    ),
}


def upgrade():
    connection = op.get_bind()
    for table, expression in CHECKS.items():
        predicate = expression.replace("NEW.", "")
        if connection.scalar(
            sa.text(f"SELECT EXISTS(SELECT 1 FROM {table} WHERE NOT ({predicate}))")
        ):
            raise RuntimeError(f"{table} 中存在不符合完整性规则的数据，请先核查再升级")
    connection.execute(
        sa.text(
            "CREATE TABLE IF NOT EXISTS retired_work_scheme_archive ("
            "entity TEXT NOT NULL, entity_id TEXT NOT NULL, "
            "payload TEXT NOT NULL, PRIMARY KEY(entity, entity_id))"
        )
    )
    op.drop_index("uq_patients_active_name", table_name="patients")
    op.create_index(
        "ix_patients_active_name", "patients", ["name"], sqlite_where=sa.text("deleted_at IS NULL")
    )
    op.create_index(
        "ix_examinations_active_patient_time",
        "examinations",
        ["patient_id", "recorded_at", "id"],
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_examinations_active_time",
        "examinations",
        ["recorded_at", "id"],
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "patient_create_requests",
        sa.Column("request_key", sa.String(36), primary_key=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("patient_id", sa.String(12), sa.ForeignKey("patients.id"), nullable=False),
    )
    for table, expression in CHECKS.items():
        for event in ("INSERT", "UPDATE"):
            op.execute(
                f"CREATE TRIGGER ck_{table}_{event.lower()} BEFORE {event} ON {table} "
                f"WHEN NOT ({expression}) "
                f"BEGIN SELECT RAISE(ABORT, 'invalid {table} values'); END"
            )


def downgrade():
    connection = op.get_bind()
    if connection.scalar(
        sa.text(
            "SELECT EXISTS(SELECT 1 FROM patients WHERE deleted_at IS NULL "
            "GROUP BY name HAVING count(*) > 1)"
        )
    ):
        raise RuntimeError("存在同名患者，无法恢复旧的唯一姓名约束")
    for table in CHECKS:
        for event in ("insert", "update"):
            op.execute(f"DROP TRIGGER ck_{table}_{event}")
    op.drop_table("patient_create_requests")
    op.drop_index("ix_examinations_active_time", table_name="examinations")
    op.drop_index("ix_examinations_active_patient_time", table_name="examinations")
    op.drop_index("ix_patients_active_name", table_name="patients")
    op.create_index(
        "uq_patients_active_name",
        "patients",
        ["name"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
