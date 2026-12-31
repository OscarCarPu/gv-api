"""HabitsRepository against the test database."""

from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from gv_api.fitness import FitnessRepository
from gv_api.habits import HabitsRepository
from gv_api.habits.errors import NotFoundError

DAY = date(2026, 3, 17)


@pytest.fixture
def repo(db: AsyncEngine) -> HabitsRepository:
    return HabitsRepository(db)


async def test_habit_round_trip(repo: HabitsRepository) -> None:
    h = await repo.create_habit("Read", None, "daily", 1, None)
    gym = await repo.create_habit("Gym", None, "weekly", 3, None)
    assert await repo.list_habits() == [h, gym]
    assert h.created_at.tzinfo is not None

    updated = await repo.update_habit(gym.id, "Gimnasio", "d", "monthly", 2, 5)
    assert updated.model_dump(exclude={"created_at"}) == {
        "id": gym.id,
        "name": "Gimnasio",
        "description": "d",
        "frequency": "monthly",
        "target_min": 2,
        "target_max": 5,
        "source": "manual",
    }
    assert await repo.get_habit(gym.id) == updated


async def test_missing_habit(repo: HabitsRepository) -> None:
    with pytest.raises(NotFoundError):
        await repo.get_habit(99)
    with pytest.raises(NotFoundError):
        await repo.update_habit(99, "X", None, "daily", None, None)
    with pytest.raises(NotFoundError):
        await repo.delete_habit(99)


async def test_logs_replace_and_go_with_the_habit(repo: HabitsRepository) -> None:
    a = await repo.create_habit("A", None, "daily", None, None)
    b = await repo.create_habit("B", None, "daily", None, None)
    await repo.upsert_log(a.id, DAY, 1)
    await repo.upsert_log(a.id, DAY, 2.5)
    await repo.upsert_log(b.id, DAY, 4)
    assert [(log.habit_id, log.log_date, log.value) for log in await repo.list_logs()] == [
        (a.id, DAY, 2.5),
        (b.id, DAY, 4),
    ]
    assert [log.value for log in await repo.list_logs(b.id)] == [4]
    await repo.delete_habit(a.id)
    assert [log.habit_id for log in await repo.list_logs()] == [b.id]


async def test_source_follows_the_fitness_links(repo: HabitsRepository, db: AsyncEngine) -> None:
    fitness = FitnessRepository(db)
    ids = [(await repo.create_habit(n, None, "weekly", 1, None)).id for n in "ABC"]
    await fitness.set_links({"workout_habit_id": ids[0], "weight_habit_id": ids[1]})
    assert [h.source for h in await repo.list_habits()] == ["workouts", "weight", "manual"]
    assert (await repo.get_habit(ids[1])).source == "weight"
    assert (await repo.update_habit(ids[0], "A2", None, "daily", None, None)).source == "workouts"

    await fitness.set_links({"workout_habit_id": None})
    assert [h.source for h in await repo.list_habits()] == ["manual", "weight", "manual"]


async def test_constraints(repo: HabitsRepository) -> None:
    with pytest.raises(IntegrityError):
        await repo.create_habit("X", None, "yearly", None, None)
    with pytest.raises(IntegrityError):
        await repo.create_habit("X", None, "daily", 5, 1)
    with pytest.raises(IntegrityError):
        await repo.upsert_log(99, DAY, 1)
