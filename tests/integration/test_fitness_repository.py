"""FitnessRepository against the test database."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from gv_api.fitness import FitnessRepository
from gv_api.fitness.errors import NotFoundError
from gv_api.fitness.schemas import LinkedHabit, LinkedHabits
from gv_api.habits import HabitsRepository


@pytest.fixture
def repo(db: AsyncEngine) -> FitnessRepository:
    return FitnessRepository(db)


async def make_task(db: AsyncEngine, name: str = "Exercise") -> int:
    async with db.begin() as conn:
        row = await conn.execute(
            text("INSERT INTO tasks (name, task_type) VALUES (:n, 'continuous') RETURNING id"),
            {"n": name},
        )
        return int(row.scalar_one())


async def test_weights_upsert_by_day_and_list_in_order(repo: FitnessRepository) -> None:
    await repo.upsert_weight(date(2026, 12, 2), Decimal("74.1"))
    first = await repo.upsert_weight(date(2026, 12, 1), Decimal("75"))
    again = await repo.upsert_weight(date(2026, 12, 1), Decimal("74.85"))
    assert again.id == first.id
    assert again.weight_kg == Decimal("74.85")
    listed = await repo.list_weights()
    assert [(w.measured_on, w.weight_kg) for w in listed] == [
        (date(2026, 12, 1), Decimal("74.85")),
        (date(2026, 12, 2), Decimal("74.10")),
    ]


async def test_delete_weight(repo: FitnessRepository) -> None:
    w = await repo.upsert_weight(date(2026, 12, 1), Decimal(75))
    await repo.delete_weight(w.id)
    assert await repo.list_weights() == []
    with pytest.raises(NotFoundError):
        await repo.delete_weight(w.id)


async def test_workouts_newest_first(repo: FitnessRepository, db: AsyncEngine) -> None:
    task = await make_task(db)
    a = await repo.create_workout(date(2026, 12, 1), "A", task, "")
    b = await repo.create_workout(date(2026, 12, 3), "B", None, "x")
    c = await repo.create_workout(date(2026, 12, 1), "C", task, "")
    assert [w.id for w in await repo.list_workouts()] == [b.id, c.id, a.id]
    assert (b.routine, b.task_id, b.comment) == ("B", None, "x")


async def test_routine_is_constrained(repo: FitnessRepository) -> None:
    with pytest.raises(IntegrityError):
        await repo.create_workout(date(2026, 12, 1), "D", None, "")


async def test_delete_workout(repo: FitnessRepository) -> None:
    w = await repo.create_workout(date(2026, 12, 1), "A", None, "")
    await repo.delete_workout(w.id)
    with pytest.raises(NotFoundError):
        await repo.delete_workout(w.id)


async def test_task_link_set_clear_and_cleared_by_task_delete(
    repo: FitnessRepository, db: AsyncEngine
) -> None:
    assert await repo.get_task_id() is None
    task = await make_task(db)
    await repo.set_links({"task_id": task})
    assert await repo.get_task_id() == task
    await repo.set_links({"task_id": None})
    assert await repo.get_task_id() is None

    await repo.set_links({"task_id": task})
    w = await repo.create_workout(date(2026, 12, 1), "A", task, "")
    async with db.begin() as conn:
        await conn.execute(text("DELETE FROM tasks WHERE id = :id"), {"id": task})
    assert await repo.get_task_id() is None
    assert [x.task_id for x in await repo.list_workouts() if x.id == w.id] == [None]


async def test_habit_links_are_independent_and_cleared_by_habit_delete(
    repo: FitnessRepository, db: AsyncEngine
) -> None:
    assert await repo.get_linked_habits() == LinkedHabits()
    task = await make_task(db)
    habits = HabitsRepository(db)
    gym = LinkedHabit(id=(await habits.create_habit("Gym", None, "weekly", 3, None)).id, name="Gym")
    kg = LinkedHabit(id=(await habits.create_habit("Kg", None, "weekly", 1, None)).id, name="Kg")

    await repo.set_links({"task_id": task})
    await repo.set_links({"weight_habit_id": kg.id})
    assert await repo.get_linked_habits() == LinkedHabits(weight_habit=kg)
    await repo.set_links({"workout_habit_id": gym.id})
    assert await repo.get_linked_habits() == LinkedHabits(workout_habit=gym, weight_habit=kg)
    assert await repo.get_task_id() == task

    with pytest.raises(NotFoundError):
        await repo.set_links({"workout_habit_id": 999999})
    with pytest.raises(NotFoundError):
        await repo.set_links({"workout_habit_id": kg.id})
    assert await repo.get_linked_habits() == LinkedHabits(workout_habit=gym, weight_habit=kg)

    await habits.delete_habit(gym.id)
    assert await repo.get_linked_habits() == LinkedHabits(weight_habit=kg)


async def test_exercises_append_per_routine_and_update(repo: FitnessRepository) -> None:
    a1 = await repo.create_exercise("A", "Prensa", "3 x 12", "")
    b1 = await repo.create_exercise("B", "Goblet", "3 x 10", "")
    a2 = await repo.create_exercise("A", "Jalón", "3 x 10", "pecho arriba")
    assert (a1.position, b1.position, a2.position) == (1, 1, 2)
    assert [e.id for e in await repo.list_exercises()] == [a1.id, a2.id, b1.id]
    updated = await repo.update_exercise(a2.id, "Jalón al pecho", "4 x 8", "")
    assert (updated.name, updated.reps, updated.notes, updated.position) == (
        "Jalón al pecho",
        "4 x 8",
        "",
        2,
    )
    with pytest.raises(NotFoundError):
        await repo.update_exercise(999, "x", "", "")


async def test_lifts_upsert_by_day_and_go_with_their_exercise(repo: FitnessRepository) -> None:
    ex = await repo.create_exercise("A", "Prensa", "3 x 12", "")
    first = await repo.upsert_lift(ex.id, date(2026, 12, 2), Decimal(80))
    again = await repo.upsert_lift(ex.id, date(2026, 12, 2), Decimal("82.5"))
    await repo.upsert_lift(ex.id, date(2026, 12, 1), Decimal(75))
    assert again.id == first.id
    assert [(lf.lifted_on, lf.weight_kg) for lf in await repo.list_lifts()] == [
        (date(2026, 12, 1), Decimal("75.00")),
        (date(2026, 12, 2), Decimal("82.50")),
    ]
    with pytest.raises(NotFoundError):
        await repo.upsert_lift(999, date(2026, 12, 1), Decimal(1))

    await repo.delete_lift(first.id)
    with pytest.raises(NotFoundError):
        await repo.delete_lift(first.id)
    await repo.delete_exercise(ex.id)
    assert await repo.list_lifts() == []
    with pytest.raises(NotFoundError):
        await repo.delete_exercise(ex.id)
