from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from gv_api.fitness.errors import NotFoundError
from gv_api.fitness.schemas import (
    ExerciseInfo,
    Lift,
    LinkedHabit,
    LinkedHabits,
    WeightEntry,
    Workout,
)
from gv_api.fitness.tables import exercise_lifts as lifts
from gv_api.fitness.tables import exercises, workouts
from gv_api.fitness.tables import fitness_settings as settings
from gv_api.fitness.tables import weight_entries as weights
from gv_api.habits.tables import habits

_WEIGHT = (weights.c.id, weights.c.measured_on, weights.c.weight_kg)
_WORKOUT = (
    workouts.c.id,
    workouts.c.done_on,
    workouts.c.routine,
    workouts.c.task_id,
    workouts.c.comment,
)

_EXERCISE = (
    exercises.c.id,
    exercises.c.routine,
    exercises.c.position,
    exercises.c.name,
    exercises.c.reps,
    exercises.c.notes,
)
_LIFT = (lifts.c.id, lifts.c.exercise_id, lifts.c.lifted_on, lifts.c.weight_kg)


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

    async def get_linked_habits(self) -> LinkedHabits:
        links = (settings.c.workout_habit_id, settings.c.weight_habit_id)
        stmt = select(habits.c.id, habits.c.name, *links).join(settings, habits.c.id.in_(links))
        async with self._engine.connect() as conn:
            rows = (await conn.execute(stmt)).all()
        found = LinkedHabits()
        for r in rows:
            habit = LinkedHabit(id=r.id, name=r.name)
            if r.id == r.workout_habit_id:
                found.workout_habit = habit
            else:
                found.weight_habit = habit
        return found

    async def set_links(self, links: Mapping[str, int | None]) -> None:
        stmt = (
            insert(settings)
            .values(id=1, **links)
            .on_conflict_do_update(index_elements=[settings.c.id], set_=links)
        )
        try:
            async with self._engine.begin() as conn:
                await conn.execute(stmt)
        except IntegrityError:
            raise NotFoundError from None

    async def list_exercises(self) -> list[ExerciseInfo]:
        stmt = select(*_EXERCISE).order_by(
            exercises.c.routine, exercises.c.position, exercises.c.id
        )
        async with self._engine.connect() as conn:
            rows = await conn.execute(stmt)
        return [ExerciseInfo.model_construct(**r._mapping) for r in rows]

    async def create_exercise(self, routine: str, name: str, reps: str, notes: str) -> ExerciseInfo:
        position = (
            select(func.coalesce(func.max(exercises.c.position), 0) + 1)
            .where(exercises.c.routine == routine)
            .scalar_subquery()
        )
        stmt = (
            exercises.insert()
            .values(routine=routine, position=position, name=name, reps=reps, notes=notes)
            .returning(*_EXERCISE)
        )
        async with self._engine.begin() as conn:
            row = (await conn.execute(stmt)).one()
        return ExerciseInfo.model_construct(**row._mapping)

    async def update_exercise(self, id: int, name: str, reps: str, notes: str) -> ExerciseInfo:
        stmt = (
            update(exercises)
            .where(exercises.c.id == id)
            .values(name=name, reps=reps, notes=notes)
            .returning(*_EXERCISE)
        )
        async with self._engine.begin() as conn:
            row = (await conn.execute(stmt)).one_or_none()
        if row is None:
            raise NotFoundError
        return ExerciseInfo.model_construct(**row._mapping)

    async def delete_exercise(self, id: int) -> None:
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(exercises).where(exercises.c.id == id))
        if result.rowcount == 0:
            raise NotFoundError

    async def list_lifts(self) -> list[Lift]:
        stmt = select(*_LIFT).order_by(lifts.c.lifted_on, lifts.c.id)
        async with self._engine.connect() as conn:
            rows = await conn.execute(stmt)
        return [Lift.model_construct(**r._mapping) for r in rows]

    async def upsert_lift(self, exercise_id: int, lifted_on: date, weight_kg: Decimal) -> Lift:
        stmt = (
            insert(lifts)
            .values(exercise_id=exercise_id, lifted_on=lifted_on, weight_kg=weight_kg)
            .on_conflict_do_update(
                index_elements=[lifts.c.exercise_id, lifts.c.lifted_on],
                set_={"weight_kg": weight_kg},
            )
            .returning(*_LIFT)
        )
        try:
            async with self._engine.begin() as conn:
                row = (await conn.execute(stmt)).one()
        except IntegrityError:
            raise NotFoundError from None
        return Lift.model_construct(**row._mapping)

    async def delete_lift(self, id: int) -> None:
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(lifts).where(lifts.c.id == id))
        if result.rowcount == 0:
            raise NotFoundError
