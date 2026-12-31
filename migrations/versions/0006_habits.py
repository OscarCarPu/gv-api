"""Habits: targets per day, week or month, and the two that fitness can link.

Revision ID: 0006_habits
Revises: 0005_exercises
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_habits"
down_revision: str | None = "0005_exercises"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE habits (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name varchar(40) NOT NULL,
            description text,
            frequency text NOT NULL DEFAULT 'daily'
                CHECK (frequency IN ('daily', 'weekly', 'monthly')),
            target_min real CHECK (target_min >= 0),
            target_max real CHECK (target_max >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (target_min <= target_max)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE habit_logs (
            habit_id integer NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
            log_date date NOT NULL,
            value real NOT NULL CHECK (value >= 0),
            PRIMARY KEY (habit_id, log_date)
        )
        """
    )
    op.execute(
        """
        ALTER TABLE fitness_settings
            ADD COLUMN workout_habit_id integer REFERENCES habits(id) ON DELETE SET NULL,
            ADD COLUMN weight_habit_id integer REFERENCES habits(id) ON DELETE SET NULL,
            ADD CONSTRAINT fitness_settings_habits_differ
                CHECK (workout_habit_id <> weight_habit_id)
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE fitness_settings DROP COLUMN workout_habit_id, DROP COLUMN weight_habit_id"
    )
    op.execute("DROP TABLE IF EXISTS habit_logs, habits")
