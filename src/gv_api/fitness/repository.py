from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from gv_api.fitness.errors import NotFoundError
from gv_api.fitness.schemas import WeightEntry, Workout
from gv_api.fitness.tables import fitness_settings as settings
from gv_api.fitness.tables import weight_entries as weights
from gv_api.fitness.tables import workouts

_WEIGHT = (weights.c.id, weights.c.measured_on, weights.c.weight_kg)
_WORKOUT = (
    workouts.c.id,
    workouts.c.done_on,
    workouts.c.routine,
    workouts.c.task_id,
    workouts.c.comment,
)


class FitnessRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def list_weights(self) -> list[WeightEntry]:
        stmt = select(*_WEIGHT).order_by(weights.c.measured_on)
        async with self._engine.connect() as conn:
            rows = await conn.execute(stmt)
        return [WeightEntry.model_construct(**r._mapping) for r in rows]

    async def upsert_weight(self, measured_on: date, weight_kg: Decimal) -> WeightEntry:
        stmt = (
            insert(weights)
            .values(measured_on=measured_on, weight_kg=weight_kg)
            .on_conflict_do_update(
                index_elements=[weights.c.measured_on], set_={"weight_kg": weight_kg}
            )
            .returning(*_WEIGHT)
        )
        async with self._engine.begin() as conn:
            row = (await conn.execute(stmt)).one()
        return WeightEntry.model_construct(**row._mapping)

    async def delete_weight(self, id: int) -> None:
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(weights).where(weights.c.id == id))
        if result.rowcount == 0:
            raise NotFoundError

    async def list_workouts(self) -> list[Workout]:
        stmt = select(*_WORKOUT).order_by(workouts.c.done_on.desc(), workouts.c.id.desc())
        async with self._engine.connect() as conn:
            rows = await conn.execute(stmt)
        return [Workout.model_construct(**r._mapping) for r in rows]

    async def create_workout(
        self, done_on: date, routine: str, task_id: int | None, comment: str
    ) -> Workout:
        stmt = (
            workouts.insert()
            .values(done_on=done_on, routine=routine, task_id=task_id, comment=comment)
            .returning(*_WORKOUT)
        )
        async with self._engine.begin() as conn:
            row = (await conn.execute(stmt)).one()
        return Workout.model_construct(**row._mapping)

    async def delete_workout(self, id: int) -> None:
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(workouts).where(workouts.c.id == id))
        if result.rowcount == 0:
            raise NotFoundError

    async def get_task_id(self) -> int | None:
        async with self._engine.connect() as conn:
            return (await conn.execute(select(settings.c.task_id))).scalar_one_or_none()

    async def set_task_id(self, task_id: int | None) -> None:
        stmt = (
            insert(settings)
            .values(id=1, task_id=task_id)
            .on_conflict_do_update(index_elements=[settings.c.id], set_={"task_id": task_id})
        )
        async with self._engine.begin() as conn:
            await conn.execute(stmt)
