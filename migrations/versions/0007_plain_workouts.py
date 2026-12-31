"""Workouts: a session is just the day it was done.

Revision ID: 0007_plain_workouts
Revises: 0006_habits
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_plain_workouts"
down_revision: str | None = "0006_habits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE workouts DROP COLUMN routine, DROP COLUMN comment")


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE workouts
            ADD COLUMN routine text NOT NULL DEFAULT 'A' CHECK (routine IN ('A', 'B', 'C')),
            ADD COLUMN comment text NOT NULL DEFAULT ''
        """
    )
