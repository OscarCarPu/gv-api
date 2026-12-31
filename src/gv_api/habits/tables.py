from sqlalchemy import (
    REAL,
    TIMESTAMP,
    CheckConstraint,
    Column,
    Date,
    ForeignKey,
    Identity,
    Integer,
    String,
    Table,
    Text,
    func,
    text,
)

from gv_api.db.metadata import metadata

habits = Table(
    "habits",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("name", String(40), nullable=False),
    Column("description", Text),
    Column("frequency", Text, nullable=False, server_default=text("'daily'")),
    Column("target_min", REAL),
    Column("target_max", REAL),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("frequency IN ('daily', 'weekly', 'monthly')"),
    CheckConstraint("target_min >= 0"),
    CheckConstraint("target_max >= 0"),
    CheckConstraint("target_min <= target_max"),
)

habit_logs = Table(
    "habit_logs",
    metadata,
    Column("habit_id", Integer, ForeignKey("habits.id", ondelete="CASCADE"), primary_key=True),
    Column("log_date", Date, primary_key=True),
    Column("value", REAL, nullable=False),
    CheckConstraint("value >= 0"),
)
