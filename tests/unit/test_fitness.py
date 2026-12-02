"""FitnessService and the fitness router, over hand-written fakes."""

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
    CreateWeightRequest,
    CreateWorkoutRequest,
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


@dataclass
class FakeRepo:
    weights: list[WeightEntry] = field(default_factory=list)
    log: list[Workout] = field(default_factory=list)
    task_id: int | None = None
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

    async def set_task_id(self, task_id: int | None) -> None:
        self._call("set_task_id", task_id)
        self.task_id = task_id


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
    assert repo.calls == [("set_task_id", 7), ("set_task_id", None)]


async def test_update_settings_rejects_an_unknown_task() -> None:
    repo = FakeRepo()
    with pytest.raises(InvalidError, match="task not found"):
        await svc(repo).update_settings(UpdateSettingsRequest(task_id=9))
    assert repo.calls == []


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
    assert await call(repo, "GET", "/fitness/settings", tasks=tasks) == (200, {"task": None})
    status, body = await call(repo, "PUT", "/fitness/settings", '{"task_id": 7}', tasks=tasks)
    assert (status, body["task"]["name"]) == (200, "Exercise")
    status, body = await call(repo, "PUT", "/fitness/settings", '{"task_id": null}', tasks=tasks)
    assert (status, body) == (200, {"task": None})
    assert await call(repo, "PUT", "/fitness/settings", '{"task_id": 8}', tasks=tasks) == (
        400,
        {"error": "task not found"},
    )
