from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    Column,
    Date,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)

from gv_api.db.metadata import metadata

weight_entries = Table(
    "weight_entries",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("measured_on", Date, nullable=False, unique=True),
    Column("weight_kg", Numeric(5, 2), nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("weight_kg > 0"),
)

workouts = Table(
    "workouts",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("done_on", Date, nullable=False, index=True),
    Column("routine", Text, nullable=False),
    Column("task_id", Integer, ForeignKey("tasks.id", ondelete="SET NULL")),
    Column("comment", Text, nullable=False, server_default=text("''")),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("routine IN ('A', 'B', 'C')"),
)

fitness_settings = Table(
    "fitness_settings",
    metadata,
    Column("id", Integer, primary_key=True, server_default=text("1")),
    Column("task_id", Integer, ForeignKey("tasks.id", ondelete="SET NULL")),
    Column("workout_habit_id", Integer, ForeignKey("habits.id", ondelete="SET NULL")),
    Column("weight_habit_id", Integer, ForeignKey("habits.id", ondelete="SET NULL")),
    CheckConstraint("id = 1"),
    CheckConstraint("workout_habit_id <> weight_habit_id", name="fitness_settings_habits_differ"),
)

exercises = Table(
    "exercises",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("routine", Text, nullable=False),
    Column("position", Integer, nullable=False),
    Column("name", Text, nullable=False),
    Column("reps", Text, nullable=False, server_default=text("''")),
    Column("notes", Text, nullable=False, server_default=text("''")),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("routine IN ('A', 'B', 'C')"),
)

exercise_lifts = Table(
    "exercise_lifts",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column(
        "exercise_id",
        Integer,
        ForeignKey("exercises.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("lifted_on", Date, nullable=False),
    Column("weight_kg", Numeric(6, 2), nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("weight_kg >= 0"),
    UniqueConstraint("exercise_id", "lifted_on"),
)
