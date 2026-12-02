"""Fitness: weight entries, workouts and the task workouts are linked to.

Revision ID: 0004_fitness
Revises: 0003_drop_habits
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_fitness"
down_revision: str | None = "0003_drop_habits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE weight_entries (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            measured_on date NOT NULL UNIQUE,
            weight_kg numeric(5,2) NOT NULL CHECK (weight_kg > 0),
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE workouts (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            done_on date NOT NULL,
            routine text NOT NULL CHECK (routine IN ('A', 'B', 'C')),
            task_id integer REFERENCES tasks(id) ON DELETE SET NULL,
            comment text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX idx_workouts_done_on ON workouts (done_on)")
    op.execute(
        """
        CREATE TABLE fitness_settings (
            id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            task_id integer REFERENCES tasks(id) ON DELETE SET NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS fitness_settings, workouts, weight_entries")
