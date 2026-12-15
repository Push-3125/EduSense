"""Add schedule_type column to exams table to distinguish exam vs self-study schedules.

Note: Shares down_revision '0022_add_search_hotpath_indexes' with 0023_chapter_decoupling_expand on feature/chapter-decoupling; re-chain/merge before landing both on main.

Revision ID: 0023_add_exam_schedule_type
Revises: 0022_add_search_hotpath_indexes
Create Date: 2026-12-15 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_add_exam_schedule_type"
down_revision: str | None = "0022_add_search_hotpath_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "exams",
        sa.Column(
            "schedule_type",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'exam'"),
        ),
    )
    op.create_check_constraint(
        "ck_exams_schedule_type",
        "exams",
        "schedule_type IN ('exam', 'study')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_exams_schedule_type", "exams", type_="check")
    op.drop_column("exams", "schedule_type")
