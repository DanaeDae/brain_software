"""Remove work schemes while preserving device snapshots and examination records."""

import json

import sqlalchemy as sa
from alembic import op

revision = "0008_remove_work_schemes"
down_revision = "0007_acquisition_sessions"
branch_labels = None
depends_on = None

NAMING = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}
DEVICE_COMPLETE = (
    "(device_id IS NULL AND device_snapshot IS NULL) OR "
    "(device_id IS NOT NULL AND device_snapshot IS NOT NULL)"
)


def upgrade():
    # Preserve retired configuration before removing it from active schema.
    connection = op.get_bind()
    connection.execute(
        sa.text(
            "CREATE TABLE IF NOT EXISTS retired_work_scheme_archive ("
            "entity TEXT NOT NULL, entity_id TEXT NOT NULL, "
            "payload TEXT NOT NULL, PRIMARY KEY(entity, entity_id))"
        )
    )
    for entity, query in (
        ("scheme", "SELECT * FROM work_schemes"),
        (
            "examination",
            "SELECT id, work_scheme_id, work_scheme_snapshot FROM examinations "
            "WHERE work_scheme_id IS NOT NULL OR work_scheme_snapshot IS NOT NULL",
        ),
        ("session", "SELECT id, work_scheme_id, snapshot FROM acquisition_sessions"),
    ):
        for row in connection.execute(sa.text(query)).mappings():
            connection.execute(
                sa.text(
                    "INSERT INTO retired_work_scheme_archive (entity, entity_id, payload) "
                    "VALUES (:entity, :id, :payload)"
                ),
                {
                    "entity": entity,
                    "id": str(row["id"]),
                    "payload": json.dumps(dict(row), ensure_ascii=False, default=str),
                },
            )
    # Temporarily remove the incoming acquisition FK before SQLite rebuilds that table.
    with op.batch_alter_table("examinations") as batch:
        batch.drop_constraint("fk_examinations_acquisition", type_="foreignkey")
        batch.drop_constraint("fk_examinations_scheme", type_="foreignkey")
        batch.drop_constraint("ck_examinations_configuration_complete", type_="check")
        batch.drop_index("ix_examinations_work_scheme_id")
        batch.drop_column("work_scheme_id")
        batch.drop_column("work_scheme_snapshot")
        batch.create_check_constraint("ck_examinations_configuration_complete", DEVICE_COMPLETE)
    with op.batch_alter_table("acquisition_sessions", naming_convention=NAMING) as batch:
        batch.drop_constraint(
            "fk_acquisition_sessions_work_scheme_id_work_schemes", type_="foreignkey"
        )
        batch.drop_column("work_scheme_id")
    with op.batch_alter_table("examinations") as batch:
        batch.create_foreign_key(
            "fk_examinations_acquisition",
            "acquisition_sessions",
            ["acquisition_session_id"],
            ["id"],
        )
    op.drop_table("work_schemes")
    # Retired metadata must also disappear from persisted acquisition snapshots.
    connection = op.get_bind()
    sessions = sa.table(
        "acquisition_sessions", sa.column("id", sa.String()), sa.column("snapshot", sa.JSON())
    )
    for row in connection.execute(sa.select(sessions)).mappings():
        snapshot = row["snapshot"]
        if isinstance(snapshot, dict):
            snapshot.pop("work_scheme_id", None)
            snapshot.pop("work_scheme_snapshot", None)
            connection.execute(
                sessions.update().where(sessions.c.id == row["id"]).values(snapshot=snapshot)
            )


def downgrade():
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM acquisition_sessions)")
    ) or connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM examinations WHERE device_id IS NOT NULL)")
    ):
        raise RuntimeError("无法恢复已删除的工作方案；含采集或设备快照的数据库请从升级前备份恢复")
    # Empty configuration data can return to the original schema.
    counts = [
        "eeg_channel_count",
        "differential_channel_count",
        "external_channel_count",
        "eeg_group_count",
        "eeg_headbox_count",
        "differential_headbox_count",
        "distributed_headbox_count",
    ]
    op.create_table(
        "work_schemes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="0"),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in counts),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.Integer(), nullable=False),
        sa.Column("disabled_at", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "disabled_at IS NULL OR is_default = 0", name="ck_work_schemes_active_default"
        ),
        sa.CheckConstraint(
            " AND ".join(f"{name} >= 0" for name in counts), name="ck_work_schemes_counts"
        ),
    )
    op.create_index(
        "uq_work_schemes_default",
        "work_schemes",
        ["is_default"],
        unique=True,
        sqlite_where=sa.text("is_default = 1"),
    )
    with op.batch_alter_table("examinations") as batch:
        batch.drop_constraint("fk_examinations_acquisition", type_="foreignkey")
    with op.batch_alter_table("acquisition_sessions") as batch:
        batch.add_column(sa.Column("work_scheme_id", sa.Integer(), nullable=False))
        batch.create_foreign_key(
            "fk_acquisition_sessions_work_scheme_id_work_schemes",
            "work_schemes",
            ["work_scheme_id"],
            ["id"],
        )
    with op.batch_alter_table("examinations") as batch:
        batch.drop_constraint("ck_examinations_configuration_complete", type_="check")
        batch.create_check_constraint(
            "ck_examinations_configuration_complete",
            "(device_id IS NULL AND work_scheme_id IS NULL AND device_snapshot IS NUL"
            "L AND work_scheme_snapshot IS NULL) OR "
            "(device_id IS NOT NULL AND work_scheme_id IS NOT NULL AND device_snapsho"
            "t IS NOT NULL AND work_scheme_snapshot IS NOT NULL)",
        )
        batch.add_column(sa.Column("work_scheme_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("work_scheme_snapshot", sa.JSON(), nullable=True))
        batch.create_foreign_key(
            "fk_examinations_scheme", "work_schemes", ["work_scheme_id"], ["id"]
        )
        batch.create_index("ix_examinations_work_scheme_id", ["work_scheme_id"])
        batch.create_foreign_key(
            "fk_examinations_acquisition",
            "acquisition_sessions",
            ["acquisition_session_id"],
            ["id"],
        )
