"""FitnessService and the fitness router, over hand-written fakes."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from gv_api import fitness
from gv_api.auth import AuthService
from gv_api.config import Config
from gv_api.core.app import create_app
from gv_api.fitness import FitnessService
from gv_api.fitness.errors import InvalidError, NotFoundError
from gv_api.fitness.schemas import (
    CreateExerciseRequest,
    CreateLiftRequest,
    CreateWeightRequest,
    CreateWorkoutRequest,
    ExerciseInfo,
    Lift,
    LinkedHabit,
    LinkedHabits,
    UpdateExerciseRequest,
    UpdateSettingsRequest,
    WeightEntry,
    Workout,
)
from gv_api.fitness.service import next_routine, week_start
from gv_api.tasks.errors import NotFoundError as TaskNotFoundError

CFG = Config(
    password="p",
    semiprivate_password="s",
    jwt_secret="secret",
    totp_secret="t",
    allowed_origins=["http://x"],
)
AUTH = AuthService(CFG)
FULL = {"Authorization": "Bearer " + AUTH.generate_token(timedelta(days=1), "full")}
SEMI = {"Authorization": "Bearer " + AUTH.generate_token(timedelta(days=1), "semi")}
MADRID = ZoneInfo("Europe/Madrid")
# Wednesday 2 Dec 2026, 23:30 UTC: already Thursday 3 Dec in Madrid.
NOW = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
TODAY = date(2026, 12, 3)


def clock() -> datetime:
    return NOW


def weight(id: int, day: date, kg: str) -> WeightEntry:
    return WeightEntry(id=id, measured_on=day, weight_kg=Decimal(kg))


def workout(id: int, day: date, routine: str = "A") -> Workout:
    return Workout(id=id, done_on=day, routine=routine, task_id=None, comment="")


def exercise(id: int, routine: str = "A", name: str = "Prensa") -> ExerciseInfo:
    return ExerciseInfo(id=id, routine=routine, position=id, name=name, reps="3 x 12", notes="")


def lift(id: int, exercise_id: int, day: date, kg: str) -> Lift:
    return Lift(id=id, exercise_id=exercise_id, lifted_on=day, weight_kg=Decimal(kg))


@dataclass
class FakeRepo:
    weights: list[WeightEntry] = field(default_factory=list)
    log: list[Workout] = field(default_factory=list)
    task_id: int | None = None
    habits: dict[int, str] = field(default_factory=dict)
    linked: dict[str, int | None] = field(default_factory=dict)
    exercises: list[ExerciseInfo] = field(default_factory=list)
    lifts: list[Lift] = field(default_factory=list)
    calls: list[tuple[object, ...]] = field(default_factory=list)
    fail: Exception | None = None

    def _call(self, *args: object) -> None:
        self.calls.append(args)
        if self.fail is not None:
            raise self.fail

    async def list_weights(self) -> list[WeightEntry]:
        self._call("list_weights")
        return sorted(self.weights, key=lambda w: w.measured_on)

    async def upsert_weight(self, measured_on: date, weight_kg: Decimal) -> WeightEntry:
        self._call("upsert_weight", measured_on, weight_kg)
        return WeightEntry(id=1, measured_on=measured_on, weight_kg=weight_kg)

    async def delete_weight(self, id: int) -> None:
        self._call("delete_weight", id)
        if id not in {w.id for w in self.weights}:
            raise NotFoundError

    async def list_workouts(self) -> list[Workout]:
        self._call("list_workouts")
        return sorted(self.log, key=lambda w: (w.done_on, w.id), reverse=True)

    async def create_workout(
        self, done_on: date, routine: str, task_id: int | None, comment: str
    ) -> Workout:
        self._call("create_workout", done_on, routine, task_id, comment)
        return Workout(id=1, done_on=done_on, routine=routine, task_id=task_id, comment=comment)

    async def delete_workout(self, id: int) -> None:
        self._call("delete_workout", id)
        if id not in {w.id for w in self.log}:
            raise NotFoundError

    async def get_task_id(self) -> int | None:
        return self.task_id

    async def get_linked_habits(self) -> LinkedHabits:
        def habit(field: str) -> LinkedHabit | None:
            id = self.linked.get(field)
            return None if id is None else LinkedHabit(id=id, name=self.habits[id])

        return LinkedHabits(
            workout_habit=habit("workout_habit_id"), weight_habit=habit("weight_habit_id")
        )

    async def set_links(self, links: Mapping[str, int | None]) -> None:
        self._call("set_links", dict(links))
        for name, id in links.items():
            if name == "task_id":
                self.task_id = id
            elif id is None or id in self.habits:
                self.linked[name] = id
            else:
                raise NotFoundError

    async def list_exercises(self) -> list[ExerciseInfo]:
        return list(self.exercises)

    async def create_exercise(self, routine: str, name: str, reps: str, notes: str) -> ExerciseInfo:
        self._call("create_exercise", routine, name, reps, notes)
        return ExerciseInfo(id=1, routine=routine, position=1, name=name, reps=reps, notes=notes)

    async def update_exercise(self, id: int, name: str, reps: str, notes: str) -> ExerciseInfo:
        self._call("update_exercise", id, name, reps, notes)
        found = [e for e in self.exercises if e.id == id]
        if not found:
            raise NotFoundError
        return found[0].model_copy(update={"name": name, "reps": reps, "notes": notes})

    async def delete_exercise(self, id: int) -> None:
        self._call("delete_exercise", id)
        if id not in {e.id for e in self.exercises}:
            raise NotFoundError

    async def list_lifts(self) -> list[Lift]:
        return list(self.lifts)

    async def upsert_lift(self, exercise_id: int, lifted_on: date, weight_kg: Decimal) -> Lift:
        self._call("upsert_lift", exercise_id, lifted_on, weight_kg)
        if exercise_id not in {e.id for e in self.exercises}:
            raise NotFoundError
        return Lift(id=1, exercise_id=exercise_id, lifted_on=lifted_on, weight_kg=weight_kg)

    async def delete_lift(self, id: int) -> None:
        self._call("delete_lift", id)
        if id not in {lf.id for lf in self.lifts}:
            raise NotFoundError


class FakeTasks:
    def __init__(self, *ids: int) -> None:
        self.ids = ids

    async def get_task(self, id: int) -> Any:
        if id not in self.ids:
            raise TaskNotFoundError
        return SimpleNamespace(
            id=id, name="Exercise", task_type="continuous", project_name="Health"
        )


def svc(repo: FakeRepo, tasks: FakeTasks | None = None) -> FitnessService:
    return FitnessService(repo, tasks or FakeTasks(), MADRID, clock)


# Pure helpers


def test_week_start_is_monday() -> None:
    assert week_start(date(2026, 12, 3)) == date(2026, 11, 30)
    assert week_start(date(2026, 11, 30)) == date(2026, 11, 30)


@pytest.mark.parametrize(
    ("routines", "expected"), [([], "A"), (["A"], "B"), (["B"], "C"), (["C", "B"], "A")]
)
def test_next_routine_follows_the_last_one(routines: list[str], expected: str) -> None:
    log = [workout(i, TODAY, r) for i, r in enumerate(routines)]
    assert next_routine(log) == expected


# Overview


async def test_empty_overview() -> None:
    o = await svc(FakeRepo()).overview()
    assert o.task is None
    assert o.weight.goal_kg == Decimal("65.00")
    assert o.weight.current_kg is None and o.weight.progress_pct is None
    assert o.workouts.total == 0 and o.workouts.next_routine == "A"
    assert o.workouts.compliance_pct == Decimal("0.0") and o.workouts.streak_weeks == 0
    assert len(o.weeks) == 12
    assert o.weeks[-1].week_start == date(2026, 11, 30)
    assert o.weeks[0].week_start == date(2026, 9, 14)


async def test_weight_stats() -> None:
    repo = FakeRepo(
        weights=[
            weight(2, date(2026, 11, 1), "73.10"),
            weight(1, date(2026, 10, 1), "75.00"),
            weight(3, date(2026, 12, 1), "73.50"),
        ]
    )
    w = (await svc(repo).overview()).weight
    assert (w.start_kg, w.current_kg, w.lowest_kg) == (
        Decimal("75.00"),
        Decimal("73.50"),
        Decimal("73.10"),
    )
    assert w.lost_kg == Decimal("1.50")
    assert w.remaining_kg == Decimal("8.50")
    assert w.progress_pct == Decimal("15.0")


async def test_weight_progress_is_clamped_and_absent_below_goal() -> None:
    gained = FakeRepo(weights=[weight(1, date(2026, 10, 1), "70"), weight(2, TODAY, "72")])
    w = (await svc(gained).overview()).weight
    assert w.progress_pct == Decimal("0.0") and w.lost_kg == Decimal("-2.00")
    below = FakeRepo(weights=[weight(1, TODAY, "64")])
    w = (await svc(below).overview()).weight
    assert w.progress_pct is None and w.remaining_kg == Decimal("0.00")


async def test_workout_stats() -> None:
    days = [
        # this week (Mon 30 Nov): 1
        date(2026, 12, 1),
        # 23 Nov week: 3
        date(2026, 11, 23),
        date(2026, 11, 25),
        date(2026, 11, 27),
        # 16 Nov week: 4 (counts as 3 for compliance)
        date(2026, 11, 16),
        date(2026, 11, 17),
        date(2026, 11, 18),
        date(2026, 11, 19),
        # 9 Nov week: 1, 2 Nov week: 0
        date(2026, 11, 10),
    ]
    log = [workout(i, d, "ABC"[i % 3]) for i, d in enumerate(days)]
    o = await svc(FakeRepo(log=log)).overview()
    wk = o.workouts
    assert wk.total == 9
    assert wk.this_week == 1
    assert wk.this_month == 1
    assert wk.by_routine == {"A": 3, "B": 3, "C": 3}
    assert wk.next_routine == "B"  # the latest (1 Dec, id 0) was A
    assert wk.compliance_pct == Decimal("58.3")  # (3 + 3 + 1 + 0) / 12
    assert wk.streak_weeks == 2
    assert [w.done for w in o.weeks[-5:]] == [0, 1, 4, 3, 1]


async def test_a_met_current_week_extends_the_streak() -> None:
    log = [workout(i, date(2026, 11, 30) + timedelta(days=i)) for i in range(3)]
    assert (await svc(FakeRepo(log=log)).overview()).workouts.streak_weeks == 1


async def test_overview_names_the_linked_task_and_drops_a_missing_one() -> None:
    o = await svc(FakeRepo(task_id=7), FakeTasks(7)).overview()
    assert o.task is not None
    assert (o.task.id, o.task.name, o.task.task_type) == (7, "Exercise", "continuous")
    assert (await svc(FakeRepo(task_id=8), FakeTasks(7)).overview()).task is None


# Writes


async def test_add_weight_defaults_to_today_in_the_zone() -> None:
    repo = FakeRepo()
    await svc(repo).add_weight(CreateWeightRequest(weight_kg=Decimal("74.456")))
    assert repo.calls == [("upsert_weight", TODAY, Decimal("74.46"))]


@pytest.mark.parametrize(
    ("req", "message"),
    [
        (CreateWeightRequest(), "weight_kg is required"),
        (CreateWeightRequest(weight_kg=Decimal(10)), "weight_kg must be between 20 and 400"),
        (CreateWeightRequest(weight_kg=Decimal(400)), "weight_kg must be between 20 and 400"),
        (
            CreateWeightRequest(weight_kg=Decimal(70), measured_on="3/12/2026"),
            "measured_on must be YYYY-MM-DD",
        ),
        (
            CreateWeightRequest(weight_kg=Decimal(70), measured_on="2026-12-04"),
            "measured_on cannot be in the future",
        ),
    ],
)
async def test_add_weight_validation(req: CreateWeightRequest, message: str) -> None:
    repo = FakeRepo()
    with pytest.raises(InvalidError, match=message):
        await svc(repo).add_weight(req)
    assert repo.calls == []


async def test_add_workout_links_the_configured_task() -> None:
    repo = FakeRepo(task_id=7)
    req = CreateWorkoutRequest(done_on="2026-12-01", routine=" b ", comment="  heavy ")
    created = await svc(repo).add_workout(req)
    assert repo.calls == [("create_workout", date(2026, 12, 1), "B", 7, "heavy")]
    assert created.task_id == 7


@pytest.mark.parametrize(
    ("req", "message"),
    [
        (CreateWorkoutRequest(routine="D"), "routine must be A, B or C"),
        (CreateWorkoutRequest(routine="A", comment="x" * 501), "comment too long"),
        (CreateWorkoutRequest(routine="A", done_on="2026-12-04"), "cannot be in the future"),
    ],
)
async def test_add_workout_validation(req: CreateWorkoutRequest, message: str) -> None:
    repo = FakeRepo()
    with pytest.raises(InvalidError, match=message):
        await svc(repo).add_workout(req)
    assert repo.calls == []


async def test_deletes() -> None:
    repo = FakeRepo(weights=[weight(1, TODAY, "70")], log=[workout(2, TODAY)])
    await svc(repo).delete_weight(1)
    await svc(repo).delete_workout(2)
    assert repo.calls == [("delete_weight", 1), ("delete_workout", 2)]
    with pytest.raises(NotFoundError):
        await svc(repo).delete_weight(9)


async def test_update_settings() -> None:
    repo = FakeRepo()
    s = await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest(task_id=7))
    assert s.task is not None and s.task.id == 7
    s = await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest(task_id=None))
    assert s.task is None
    assert repo.calls == [("set_links", {"task_id": 7}), ("set_links", {"task_id": None})]


async def test_update_settings_rejects_an_unknown_task() -> None:
    repo = FakeRepo()
    with pytest.raises(InvalidError, match="task not found"):
        await svc(repo).update_settings(UpdateSettingsRequest(task_id=9))
    assert repo.calls == []


async def test_each_link_changes_on_its_own() -> None:
    repo = FakeRepo(habits={1: "Gym", 2: "Weight"})
    s = await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest(task_id=7))
    s = await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest(workout_habit_id=1))
    s = await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest(weight_habit_id=2))
    assert s.task is not None and s.task.id == 7
    assert (s.workout_habit, s.weight_habit) == (
        LinkedHabit(id=1, name="Gym"),
        LinkedHabit(id=2, name="Weight"),
    )
    assert await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest()) == s
    o = await svc(repo, FakeTasks(7)).overview()
    assert (o.workout_habit, o.weight_habit) == (s.workout_habit, s.weight_habit)
    s = await svc(repo, FakeTasks(7)).update_settings(UpdateSettingsRequest(workout_habit_id=None))
    assert s.task is not None
    assert (s.workout_habit, s.weight_habit) == (None, LinkedHabit(id=2, name="Weight"))


async def test_links_can_be_swapped_but_not_shared() -> None:
    repo = FakeRepo(
        habits={1: "Gym", 2: "Weight"}, linked={"workout_habit_id": 1, "weight_habit_id": 2}
    )
    for req in (
        UpdateSettingsRequest(workout_habit_id=2),
        UpdateSettingsRequest(weight_habit_id=1),
        UpdateSettingsRequest(workout_habit_id=3, weight_habit_id=3),
    ):
        with pytest.raises(InvalidError, match="a habit cannot follow both workouts and weight"):
            await svc(repo).update_settings(req)
    assert repo.calls == []
    s = await svc(repo).update_settings(
        UpdateSettingsRequest(workout_habit_id=2, weight_habit_id=1)
    )
    assert s.workout_habit is not None and s.workout_habit.id == 2


async def test_update_settings_rejects_an_unknown_habit() -> None:
    with pytest.raises(InvalidError, match="habit not found"):
        await svc(FakeRepo()).update_settings(UpdateSettingsRequest(weight_habit_id=9))


# Router


async def ping() -> None:
    return None


async def call(
    repo: FakeRepo,
    method: str,
    path: str,
    body: str | None = None,
    headers: Any = FULL,
    tasks: FakeTasks | None = None,
) -> tuple[int, Any]:
    app = create_app(CFG, ping=ping, routers=[fitness.router])
    app.state.container = SimpleNamespace(
        services={AuthService: AUTH, FitnessService: svc(repo, tasks)}
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        resp = await c.request(method, path, content=body, headers=headers)
    if resp.headers.get("content-type") == "application/json":
        return resp.status_code, resp.json()
    return resp.status_code, resp.text


async def test_overview_needs_a_full_token() -> None:
    assert (await call(FakeRepo(), "GET", "/fitness", headers=SEMI))[0] == 401
    assert (await call(FakeRepo(), "GET", "/fitness", headers={}))[0] == 401


async def test_overview_wire_format() -> None:
    repo = FakeRepo(weights=[weight(1, TODAY, "74.5")], log=[workout(3, TODAY, "C")])
    status, body = await call(repo, "GET", "/fitness")
    assert status == 200
    assert body["weights"] == [{"id": 1, "measured_on": "2026-12-03", "weight_kg": "74.5"}]
    assert body["log"] == [
        {"id": 3, "done_on": "2026-12-03", "routine": "C", "task_id": None, "comment": ""}
    ]
    assert body["weight"]["goal_kg"] == "65.00"
    assert body["workouts"]["next_routine"] == "A"
    assert body["weeks"][-1] == {"week_start": "2026-11-30", "done": 1, "target": 3}


async def test_overview_error() -> None:
    repo = FakeRepo(fail=RuntimeError("db"))
    assert await call(repo, "GET", "/fitness") == (
        500,
        {"error": "Failed to load fitness overview"},
    )


async def test_add_weight() -> None:
    repo = FakeRepo()
    status, body = await call(
        repo, "POST", "/fitness/weights", '{"measured_on": "2026-12-01", "weight_kg": 74.3}'
    )
    assert (status, body) == (
        201,
        {"id": 1, "measured_on": "2026-12-01", "weight_kg": "74.30"},
    )


@pytest.mark.parametrize(
    ("path", "body", "expected"),
    [
        ("/fitness/weights", "[", (400, {"error": "invalid body"})),
        ("/fitness/weights", '{"weight_kg": "abc"}', (400, {"error": "invalid body"})),
        ("/fitness/weights", "{}", (400, {"error": "weight_kg is required"})),
        ("/fitness/workouts", '{"routine": "Z"}', (400, {"error": "routine must be A, B or C"})),
        ("/fitness/settings", '{"task_id": "x"}', (400, {"error": "invalid body"})),
    ],
)
async def test_write_validation(path: str, body: str, expected: tuple[int, Any]) -> None:
    method = "PUT" if path.endswith("settings") else "POST"
    assert await call(FakeRepo(), method, path, body) == expected


async def test_add_workout() -> None:
    repo = FakeRepo(task_id=5)
    status, body = await call(repo, "POST", "/fitness/workouts", '{"routine": "A"}')
    assert (status, body) == (
        201,
        {"id": 1, "done_on": "2026-12-03", "routine": "A", "task_id": 5, "comment": ""},
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/fitness/weights/abc", (400, {"error": "invalid weight id"})),
        ("/fitness/weights/9", (404, {"error": "not found"})),
        ("/fitness/weights/1", (204, "")),
        ("/fitness/workouts/0", (400, {"error": "invalid workout id"})),
        ("/fitness/workouts/9", (404, {"error": "not found"})),
        ("/fitness/workouts/2", (204, "")),
    ],
)
async def test_delete(path: str, expected: tuple[int, Any]) -> None:
    repo = FakeRepo(weights=[weight(1, TODAY, "70")], log=[workout(2, TODAY)])
    assert await call(repo, "DELETE", path) == expected


async def test_settings_round_trip() -> None:
    repo = FakeRepo()
    tasks = FakeTasks(7)
    empty = {"task": None, "workout_habit": None, "weight_habit": None}
    assert await call(repo, "GET", "/fitness/settings", tasks=tasks) == (200, empty)
    status, body = await call(repo, "PUT", "/fitness/settings", '{"task_id": 7}', tasks=tasks)
    assert (status, body["task"]["name"]) == (200, "Exercise")
    status, body = await call(repo, "PUT", "/fitness/settings", '{"task_id": null}', tasks=tasks)
    assert (status, body) == (200, empty)
    assert await call(repo, "PUT", "/fitness/settings", '{"task_id": 8}', tasks=tasks) == (
        400,
        {"error": "task not found"},
    )


# Exercises


async def test_overview_groups_lifts_by_exercise() -> None:
    repo = FakeRepo(
        exercises=[exercise(1), exercise(2, "B", "Goblet")],
        lifts=[
            lift(3, 1, date(2026, 12, 1), "60"),
            lift(1, 1, date(2026, 11, 20), "50"),
            lift(2, 1, date(2026, 11, 27), "65"),
        ],
    )
    first, second = (await svc(repo).overview()).exercises
    assert [lf.id for lf in first.lifts] == [1, 2, 3]
    assert (first.last_kg, first.best_kg) == (Decimal(60), Decimal(65))
    assert (second.lifts, second.last_kg, second.best_kg) == ([], None, None)


async def test_add_exercise_trims_and_uppercases() -> None:
    repo = FakeRepo()
    req = CreateExerciseRequest(routine=" c ", name="  Hip thrust ", reps=" 3 x 12 ", notes=" x ")
    created = await svc(repo).add_exercise(req)
    assert repo.calls == [("create_exercise", "C", "Hip thrust", "3 x 12", "x")]
    assert created.name == "Hip thrust"


@pytest.mark.parametrize(
    ("req", "message"),
    [
        (CreateExerciseRequest(routine="D", name="x"), "routine must be A, B or C"),
        (CreateExerciseRequest(routine="A", name="  "), "name is required"),
        (CreateExerciseRequest(routine="A", name="x" * 101), "name too long"),
        (CreateExerciseRequest(routine="A", name="x", reps="r" * 51), "reps too long"),
        (CreateExerciseRequest(routine="A", name="x", notes="n" * 301), "notes too long"),
    ],
)
async def test_add_exercise_validation(req: CreateExerciseRequest, message: str) -> None:
    repo = FakeRepo()
    with pytest.raises(InvalidError, match=message):
        await svc(repo).add_exercise(req)
    assert repo.calls == []


async def test_update_and_delete_exercise() -> None:
    repo = FakeRepo(exercises=[exercise(4)])
    updated = await svc(repo).update_exercise(
        4, UpdateExerciseRequest(name="Prensa 45°", reps="4 x 8")
    )
    assert (updated.name, updated.reps, updated.notes) == ("Prensa 45°", "4 x 8", "")
    await svc(repo).delete_exercise(4)
    with pytest.raises(NotFoundError):
        await svc(repo).update_exercise(9, UpdateExerciseRequest(name="x"))
    with pytest.raises(InvalidError, match="name is required"):
        await svc(repo).update_exercise(4, UpdateExerciseRequest())


async def test_add_lift_defaults_to_today_and_rounds() -> None:
    repo = FakeRepo(exercises=[exercise(4)])
    await svc(repo).add_lift(4, CreateLiftRequest(weight_kg=Decimal("42.505")))
    assert repo.calls == [("upsert_lift", 4, TODAY, Decimal("42.50"))]


@pytest.mark.parametrize(
    ("req", "message"),
    [
        (CreateLiftRequest(), "weight_kg is required"),
        (CreateLiftRequest(weight_kg=Decimal(-1)), "weight_kg must be at least 0"),
        (CreateLiftRequest(weight_kg=Decimal(1000)), "weight_kg must be at least 0"),
        (CreateLiftRequest(weight_kg=Decimal(10), lifted_on="2026-12-04"), "cannot be in"),
    ],
)
async def test_add_lift_validation(req: CreateLiftRequest, message: str) -> None:
    repo = FakeRepo(exercises=[exercise(4)])
    with pytest.raises(InvalidError, match=message):
        await svc(repo).add_lift(4, req)
    assert repo.calls == []


async def test_exercise_routes() -> None:
    repo = FakeRepo(exercises=[exercise(4)], lifts=[lift(7, 4, TODAY, "40")])
    status, body = await call(repo, "GET", "/fitness")
    assert status == 200
    assert body["exercises"] == [
        {
            "id": 4,
            "routine": "A",
            "position": 4,
            "name": "Prensa",
            "reps": "3 x 12",
            "notes": "",
            "last_kg": "40",
            "best_kg": "40",
            "lifts": [{"id": 7, "exercise_id": 4, "lifted_on": "2026-12-03", "weight_kg": "40"}],
        }
    ]
    assert await call(repo, "POST", "/fitness/exercises", '{"routine": "B", "name": "Goblet"}') == (
        201,
        {"id": 1, "routine": "B", "position": 1, "name": "Goblet", "reps": "", "notes": ""},
    )
    status, body = await call(repo, "PUT", "/fitness/exercises/4", '{"name": "Prensa"}')
    assert (status, body["name"]) == (200, "Prensa")
    assert await call(repo, "PUT", "/fitness/exercises/9", '{"name": "x"}') == (
        404,
        {"error": "not found"},
    )
    assert await call(repo, "POST", "/fitness/exercises/4/lifts", '{"weight_kg": 45}') == (
        201,
        {"id": 1, "exercise_id": 4, "lifted_on": "2026-12-03", "weight_kg": "45.00"},
    )
    assert (await call(repo, "POST", "/fitness/exercises/9/lifts", '{"weight_kg": 1}'))[0] == 404
    assert (await call(repo, "POST", "/fitness/exercises/x/lifts", "{}"))[0] == 400
    assert await call(repo, "DELETE", "/fitness/lifts/7") == (204, "")
    assert (await call(repo, "DELETE", "/fitness/lifts/8"))[0] == 404
    assert await call(repo, "DELETE", "/fitness/exercises/4") == (204, "")
    assert (await call(repo, "DELETE", "/fitness/exercises/5"))[0] == 404
