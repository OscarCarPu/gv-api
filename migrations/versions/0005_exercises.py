# ruff: noqa: RUF001
"""Fitness: exercises per routine and the weight lifted on each.

Revision ID: 0005_exercises
Revises: 0004_fitness
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_exercises"
down_revision: str | None = "0004_fitness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PLAN = [
    (
        "A",
        "Prensa de piernas",
        "3 × 12",
        "Pies a la anchura de la cadera, baja hasta 90° sin despegar la zona lumbar del respaldo",
    ),
    (
        "A",
        "Press de pecho en máquina",
        "3 × 10",
        "Agarres a la altura del pecho, empuja sin bloquear los codos",
    ),
    (
        "A",
        "Jalón al pecho",
        "3 × 10",
        "Pecho arriba, lleva la barra a la parte alta del pecho con los codos hacia abajo",
    ),
    ("A", "Curl femoral", "3 × 12", "Rodilla alineada con el eje de la máquina, vuelta lenta"),
    ("A", "Plancha", "3 × 20-30 s", "Cuerpo recto, glúteos y abdomen apretados"),
    (
        "B",
        "Sentadilla goblet",
        "3 × 10",
        "Mancuerna pegada al pecho, rodillas hacia las puntas de los pies, espalda recta",
    ),
    (
        "B",
        "Press de hombros con mancuernas",
        "3 × 10",
        "Sentado con respaldo, abdomen firme, sin arquear la espalda baja",
    ),
    (
        "B",
        "Remo sentado en polea",
        "3 × 12",
        "Torso quieto, lleva los codos atrás y aprieta las escápulas",
    ),
    (
        "B",
        "Peso muerto rumano con mancuernas",
        "3 × 10",
        "Cadera hacia atrás, rodillas casi rectas,"
        " baja hasta media espinilla con la espalda neutra",
    ),
    (
        "B",
        "Dead bug",
        "3 × 8 por lado",
        "Espalda baja pegada al suelo, brazo y pierna contrarios, movimiento lento",
    ),
    (
        "C",
        "Zancadas asistidas",
        "3 × 10 por pierna",
        "Agárrate a un soporte o a la máquina Smith, rodilla delantera sobre el tobillo",
    ),
    (
        "C",
        "Press inclinado con mancuernas",
        "3 × 10",
        "Banco a 30°, baja las mancuernas hasta la altura del pecho",
    ),
    ("C", "Remo en máquina", "3 × 10", "Pecho apoyado, codos hacia atrás pegados al cuerpo"),
    (
        "C",
        "Hip thrust",
        "3 × 12",
        "Espalda alta en el banco, sube y aprieta 1 s arriba sin arquear la zona lumbar",
    ),
    (
        "C",
        "Press Pallof",
        "3 × 10 por lado",
        "De lado a la polea, empuja al frente sin dejar que el torso gire",
    ),
]


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE exercises (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            routine text NOT NULL CHECK (routine IN ('A', 'B', 'C')),
            position integer NOT NULL,
            name text NOT NULL,
            reps text NOT NULL DEFAULT '',
            notes text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE exercise_lifts (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            exercise_id integer NOT NULL REFERENCES exercises(id) ON DELETE CASCADE,
            lifted_on date NOT NULL,
            weight_kg numeric(6,2) NOT NULL CHECK (weight_kg >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (exercise_id, lifted_on)
        )
        """
    )
    insert = sa.text(
        "INSERT INTO exercises (routine, position, name, reps, notes)"
        " VALUES (:routine, :position, :name, :reps, :notes)"
    )
    positions: dict[str, int] = {}
    for routine, name, reps, notes in PLAN:
        positions[routine] = positions.get(routine, 0) + 1
        op.get_bind().execute(
            insert,
            {
                "routine": routine,
                "position": positions[routine],
                "name": name,
                "reps": reps,
                "notes": notes,
            },
        )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS exercise_lifts, exercises")
