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
    CheckConstraint("id = 1"),
)
