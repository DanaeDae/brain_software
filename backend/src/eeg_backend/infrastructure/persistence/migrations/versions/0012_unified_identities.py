"""Retained compatibility for databases upgraded during the withdrawn ID rollout.

These additive fields do not enable numbering settings or new business-code generation.
Do not drop them or rewrite existing keys/paths when restoring legacy application behavior.
"""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0012_unified_identities"
down_revision = "0011_database_integrity"
branch_labels = None
depends_on = None


def upgrade():
    from eeg_backend.infrastructure.persistence.models import (
        IdentityConfiguration,
        IdentitySequence,
        RecordFile,
    )

    db = op.get_bind()
    if not db.connection.driver_connection.in_transaction:
        db.exec_driver_sql("BEGIN IMMEDIATE")
    for table in (IdentityConfiguration.__table__, IdentitySequence.__table__):
        table.create(db, checkfirst=True)
    db.execute(
        sa.text("INSERT OR IGNORE INTO identity_configuration(id,node_uid) VALUES(1,:uid)"),
        {"uid": str(uuid4())},
    )
    additions = {
        "patients": [
            ("patient_uid", sa.String(36)),
            ("patient_code", sa.String(64)),
            ("origin_node_uid", sa.String(36)),
            ("version", sa.Integer()),
        ],
        "examinations": [
            ("examination_uid", sa.String(36)),
            ("origin_node_uid", sa.String(36)),
            ("version", sa.Integer()),
        ],
        "acquisition_sessions": [
            ("examination_uid", sa.String(36)),
            ("examination_code", sa.String(64)),
            ("origin_node_uid", sa.String(36)),
        ],
    }
    for table, columns in additions.items():
        existing = {column["name"] for column in sa.inspect(db).get_columns(table)}
        for name, type_ in columns:
            if name not in existing:
                op.add_column(
                    table,
                    sa.Column(
                        name,
                        type_,
                        nullable=True,
                        server_default="1" if name == "version" else None,
                    ),
                )
    for table, uid in (("patients", "patient_uid"), ("examinations", "examination_uid")):
        for row in db.execute(sa.text(f"SELECT id FROM {table} WHERE {uid} IS NULL")).fetchall():
            db.execute(
                sa.text(f"UPDATE {table} SET {uid}=:uid WHERE id=:id"),
                {"uid": str(uuid4()), "id": row.id},
            )
        db.execute(sa.text(f"UPDATE {table} SET version=1 WHERE version IS NULL"))
    db.execute(sa.text("UPDATE patients SET patient_code=id WHERE patient_code IS NULL"))
    for table, column in (
        ("patients", "patient_uid"),
        ("patients", "patient_code"),
        ("examinations", "examination_uid"),
        ("acquisition_sessions", "examination_uid"),
        ("acquisition_sessions", "examination_code"),
    ):
        db.execute(
            sa.text(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_{column} ON {table} ({column})")
        )
    RecordFile.__table__.create(db, checkfirst=True)
    rows = (
        db.execute(
            sa.text(
                "SELECT * FROM examinations WHERE NOT EXISTS (SELECT 1 FROM"
                " record_files WHERE record_files.examination_uid=examinations.examination_uid)"
            )
        )
        .mappings()
        .all()
    )
    for row in rows:
        uid = str(uuid4())
        db.execute(
            RecordFile.__table__.insert().values(
                file_uid=uid,
                examination_uid=row["examination_uid"],
                file_code=f"LEGACY-{uid}",
                kind="RAW" if row["source_type"] == "synthetic" else "LEGACY",
                ordinal=1,
                filename=row["filename"],
                storage_key=row["storage_key"],
                size_bytes=row["size_bytes"],
                version=1,
                deleted_at=row["deleted_at"],
            )
        )


def downgrade():
    raise RuntimeError("统一标识迁移保留永久身份，不能降级删除；请恢复升级前备份")
