from datetime import date

from sqlalchemy import case, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from gv_api.fitness.tables import fitness_settings as settings
from gv_api.habits.errors import NotFoundError
from gv_api.habits.schemas import Habit, HabitLog
from gv_api.habits.tables import habit_logs, habits

_SOURCE = case(
    (habits.c.id.in_(select(settings.c.weight_habit_id)), "weight"),
    (habits.c.id.in_(select(settings.c.workout_habit_id)), "workouts"),
    else_="manual",
).label("source")
_HABIT = (
    habits.c.id,
    habits.c.name,
    habits.c.description,
    habits.c.frequency,
    habits.c.target_min,
    habits.c.target_max,
    _SOURCE,
    habits.c.created_at,
)
_LOG = (habit_logs.c.habit_id, habit_logs.c.log_date, habit_logs.c.value)


class HabitsRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def list_habits(self) -> list[Habit]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(*_HABIT).order_by(habits.c.id))
        return [Habit.model_construct(**r._mapping) for r in rows]

    async def get_habit(self, id: int) -> Habit:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(*_HABIT).where(habits.c.id == id))).one_or_none()
        if row is None:
            raise NotFoundError
        return Habit.model_construct(**row._mapping)

    async def create_habit(
        self,
        name: str,
        description: str | None,
        frequency: str,
        target_min: float | None,
        target_max: float | None,
    ) -> Habit:
        stmt = (
            habits.insert()
            .values(
                name=name,
                description=description,
                frequency=frequency,
                target_min=target_min,
                target_max=target_max,
            )
            .returning(*_HABIT)
        )
        async with self._engine.begin() as conn:
            row = (await conn.execute(stmt)).one()
        return Habit.model_construct(**row._mapping)

    async def update_habit(
        self,
        id: int,
        name: str,
        description: str | None,
        frequency: str,
        target_min: float | None,
        target_max: float | None,
    ) -> Habit:
        stmt = (
            update(habits)
            .where(habits.c.id == id)
            .values(
                name=name,
                description=description,
                frequency=frequency,
                target_min=target_min,
                target_max=target_max,
            )
            .returning(*_HABIT)
        )
        async with self._engine.begin() as conn:
            row = (await conn.execute(stmt)).one_or_none()
        if row is None:
            raise NotFoundError
        return Habit.model_construct(**row._mapping)

    async def delete_habit(self, id: int) -> None:
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(habits).where(habits.c.id == id))
        if result.rowcount == 0:
            raise NotFoundError

    async def list_logs(self, habit_id: int | None = None) -> list[HabitLog]:
        stmt = select(*_LOG).order_by(habit_logs.c.habit_id, habit_logs.c.log_date)
        if habit_id is not None:
            stmt = stmt.where(habit_logs.c.habit_id == habit_id)
        async with self._engine.connect() as conn:
            rows = await conn.execute(stmt)
        return [HabitLog.model_construct(**r._mapping) for r in rows]

    async def upsert_log(self, habit_id: int, day: date, value: float) -> None:
        stmt = insert(habit_logs).values(habit_id=habit_id, log_date=day, value=value)
        stmt = stmt.on_conflict_do_update(
            index_elements=[habit_logs.c.habit_id, habit_logs.c.log_date],
            set_={"value": stmt.excluded.value},
        )
        async with self._engine.begin() as conn:
            await conn.execute(stmt)
