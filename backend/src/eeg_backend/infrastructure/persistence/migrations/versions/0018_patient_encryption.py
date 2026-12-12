"""Protect patient personal/clinical fields and retain keyed substring lookup."""

from datetime import date
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

from eeg_backend.infrastructure.security.fields import FieldCipher
from eeg_backend.infrastructure.security.keys import KeyStore
from eeg_backend.infrastructure.security.patient_data import patient_context

revision = "0018_patient_encryption"
down_revision = "0017_patient_display_names"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    settings = connection.info["eeg_settings"]
    op.create_table(
        "patient_encryption_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key_id", sa.String(36), nullable=False),
        sa.Column("key_check", sa.String(64), nullable=False),
        sa.Column("cleanup_complete", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("id = 1", name="ck_patient_encryption_singleton"),
    )
    key_id = str(uuid4())
    cipher = FieldCipher(key_id, KeyStore(settings).create(key_id))
    connection.execute(
        sa.text(
            "INSERT INTO patient_encryption_state(id,key_id,key_check) "
            "VALUES (1,:key_id,:key_check)"
        ),
        {"key_id": key_id, "key_check": cipher.key_check()},
    )
    op.add_column(
        "patients", sa.Column("private_data", sa.Text(), nullable=False, server_default="")
    )
    op.add_column(
        "patients", sa.Column("name_index", sa.String(64), nullable=False, server_default="")
    )
    op.drop_index("ix_patients_active_name", table_name="patients")
    op.create_index(
        "ix_patients_active_name",
        "patients",
        ["name_index"],
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    terms = op.create_table(
        "patient_name_terms",
        sa.Column(
            "patient_id",
            sa.String(32),
            sa.ForeignKey("patients.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("token", sa.String(64), primary_key=True),
    )
    op.create_index("ix_patient_name_terms_token", "patient_name_terms", ["token"])
    last_id = ""
    while True:
        rows = (
            connection.execute(
                sa.text(
                    "SELECT id,patient_uid,name,display_name,birth_date,sex,disease_type,"
                    "onset_date,"
                    "clinical_notes FROM patients WHERE id > :last_id ORDER BY id LIMIT 200"
                ),
                {"last_id": last_id},
            )
            .mappings()
            .all()
        )
        if not rows:
            break
        for row in rows:
            payload = {
                name: row[name]
                for name in (
                    "name",
                    "display_name",
                    "birth_date",
                    "sex",
                    "disease_type",
                    "onset_date",
                    "clinical_notes",
                )
            }
            # Legacy clients represented an unset optional date as either NULL or
            # an empty string. Normalize only that absence; invalid dates must stop
            # the transaction rather than commit an unreadable encrypted payload.
            if payload["onset_date"] == "":
                payload["onset_date"] = None
            try:
                date.fromisoformat(payload["birth_date"])
                if payload["onset_date"] is not None:
                    date.fromisoformat(payload["onset_date"])
            except (TypeError, ValueError) as error:
                raise RuntimeError("患者日期不符合规则，请核查旧库后重试升级") from error
            connection.execute(
                sa.text(
                    "UPDATE patients SET private_data=:sealed,name_index=:name_index,"
                    "name='',display_name='',birth_date='1900-01-01',sex='unknown',"
                    "disease_type='',onset_date=NULL,clinical_notes='' WHERE id=:id"
                ),
                {
                    "id": row["id"],
                    "sealed": cipher.encrypt(
                        payload, patient_context(row["id"], row["patient_uid"])
                    ),
                    "name_index": cipher.name_digest(row["name"]),
                },
            )
            tokens = cipher.name_tokens(row["name"])
            if tokens:
                connection.execute(
                    sa.insert(terms),
                    [{"patient_id": row["id"], "token": token} for token in sorted(tokens)],
                )
        last_id = rows[-1]["id"]
    # Prevent accidental reintroduction of plaintext through old SQL write paths.
    predicate = (
        "NEW.name != '' OR NEW.display_name != '' OR NEW.birth_date != '1900-01-01' "
        "OR NEW.sex != 'unknown' OR NEW.disease_type != '' OR NEW.onset_date IS NOT NULL "
        "OR NEW.clinical_notes != '' OR NEW.private_data NOT LIKE 'sm4-gcm$v1$%' "
        "OR length(NEW.name_index) != 64"
    )
    for operation in ("INSERT", "UPDATE"):
        op.execute(
            f"CREATE TRIGGER ck_patient_protected_{operation.lower()} "
            f"BEFORE {operation} ON patients "
            f"WHEN {predicate} BEGIN SELECT RAISE(ABORT, 'patient encryption required'); END"
        )


def downgrade():
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM patients)")):
        raise RuntimeError("加密患者数据不能自动降级为明文，请使用已验证的数据恢复流程")
    for operation in ("insert", "update"):
        op.execute(f"DROP TRIGGER ck_patient_protected_{operation}")
    op.drop_index("ix_patient_name_terms_token", table_name="patient_name_terms")
    op.drop_table("patient_name_terms")
    op.drop_index("ix_patients_active_name", table_name="patients")
    op.drop_column("patients", "private_data")
    op.drop_column("patients", "name_index")
    op.create_index(
        "ix_patients_active_name", "patients", ["name"], sqlite_where=sa.text("deleted_at IS NULL")
    )
    op.drop_table("patient_encryption_state")
