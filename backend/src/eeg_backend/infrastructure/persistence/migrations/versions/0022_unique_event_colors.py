"""Give each active event a distinct color while retaining marker snapshots."""

from itertools import chain
from time import time

import sqlalchemy as sa
from alembic import op

revision = "0022_unique_event_colors"
down_revision = "0021_wiki_event_presets"
branch_labels = None
depends_on = None

# The remaining colors from the project's channel palette.
SPARE_COLORS = (
    "#54519C",
    "#006C92",
    "#835E30",
    "#4B6A4D",
    "#8C3851",
    "#5E5380",
    "#30678A",
    "#78602D",
    "#8C483B",
    "#52615A",
)


def available_colors():
    # An odd step traverses the entire 24-bit RGB space without adjacent shades.
    extra = (f"#{index * 0x9E3779 % 0x1000000:06X}" for index in range(0x1000000))
    return chain(SPARE_COLORS, extra)


def upgrade():
    bind = op.get_bind()
    rows = (
        bind.execute(
            sa.text(
                "SELECT event_uid,color FROM event_definitions WHERE deleted_at IS NULL "
                "ORDER BY CASE type WHEN 'custom' THEN 0 ELSE 1 END, created_at, event_uid"
            )
        )
        .mappings()
        .all()
    )
    used = {row["color"].upper() for row in rows}
    seen = set()
    candidates = (color for color in available_colors() if color not in used)
    now = int(time())
    for row in rows:
        original = row["color"].upper()
        if original not in seen:
            seen.add(original)
            continue
        color = next(candidates)
        used.add(color)
        bind.execute(
            sa.text(
                "UPDATE event_definitions SET color=:color, version=version+1, "
                "updated_at=:now, updated_by=NULL WHERE event_uid=:uid"
            ),
            {"color": color, "now": now, "uid": row["event_uid"]},
        )
    op.execute(
        "CREATE UNIQUE INDEX uq_event_active_color ON event_definitions(color COLLATE NOCASE) "
        "WHERE deleted_at IS NULL"
    )


def downgrade():
    op.drop_index("uq_event_active_color", table_name="event_definitions")
