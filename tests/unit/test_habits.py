"""HabitsService and the habits router, over hand-written fakes."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from gv_api import habits
from gv_api.auth import AuthService
from gv_api.config import Config
from gv_api.core.app import create_app
from gv_api.fitness.errors import InvalidError as FitnessInvalidError
from gv_api.fitness.schemas import CreateWeightRequest, WeightEntry, Workout
from gv_api.habits import HabitsService
from gv_api.habits.errors import InvalidError, NotFoundError
from gv_api.habits.schemas import Habit, HabitLog, HabitWithLog, LogUpsertRequest
from gv_api.habits.service import streaks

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
# Wednesday 18 Mar 2026, 23:30 UTC: already Thursday 19 Mar in Madrid.
NOW = datetime(2026, 3, 18, 23, 30, tzinfo=UTC)


def d(iso: str) -> date:
    return date.fromisoformat(iso)


def habit(id: int = 1, created: str = "2026-03-19", **kw: object) -> Habit:
    base: dict[str, object] = {
        "id": id,
        "name": "h",
        "description": None,
        "frequency": "daily",
        "target_min": None,
        "target_max": None,
        "source": "manual",
        "created_at": datetime.fromisoformat(created + "T12:00:00+00:00"),
    }
    return Habit.model_construct(**(base | kw))


def logs(values: dict[str, float], habit_id: int = 1) -> list[HabitLog]:
    return [HabitLog(habit_id=habit_id, log_date=d(k), value=v) for k, v in values.items()]


@dataclass
class FakeRepo:
    habits: list[Habit] = field(default_factory=list)
    logs: list[HabitLog] = field(default_factory=list)
    calls: list[tuple[object, ...]] = field(default_factory=list)
    fail: Exception | None = None

    def _call(self, *args: object) -> None:
        self.calls.append(args)
        if self.fail is not None:
            raise self.fail

    async def list_habits(self) -> list[Habit]:
        self._call("list_habits")
        return self.habits

    async def get_habit(self, id: int) -> Habit:
        self._call("get_habit", id)
        for h in self.habits:
            if h.id == id:
                return h
        raise NotFoundError

    async def create_habit(
        self,
        name: str,
        description: str | None,
        frequency: str,
        target_min: float | None,
        target_max: float | None,
    ) -> Habit:
        self._call("create", name, description, frequency, target_min, target_max)
        return habit(name=name, frequency=frequency)

    async def update_habit(
        self,
        id: int,
        name: str,
        description: str | None,
        frequency: str,
        target_min: float | None,
        target_max: float | None,
    ) -> Habit:
        self._call("update", id, name, description, frequency, target_min, target_max)
        await self.get_habit(id)
        return habit(id, name=name, frequency=frequency)

    async def delete_habit(self, id: int) -> None:
        self._call("delete", id)
        await self.get_habit(id)

    async def list_logs(self, habit_id: int | None = None) -> list[HabitLog]:
        self._call("list_logs", habit_id)
        return [log for log in self.logs if habit_id in (None, log.habit_id)]

    async def upsert_log(self, habit_id: int, day: date, value: float) -> None:
        self._call("upsert_log", habit_id, day, value)


@dataclass
class FakeFitness:
    kgs: dict[str, str] = field(default_factory=dict)
    days: list[str] = field(default_factory=list)
    calls: list[tuple[object, ...]] = field(default_factory=list)
    fail: Exception | None = None

    async def weights(self) -> list[WeightEntry]:
        return [
            WeightEntry(id=i, measured_on=d(day), weight_kg=Decimal(kg))
            for i, (day, kg) in enumerate(self.kgs.items(), 1)
        ]

    async def workouts(self) -> list[Workout]:
        return [Workout(id=i, done_on=d(day)) for i, day in enumerate(self.days, 1)]

    async def add_weight(self, req: CreateWeightRequest) -> WeightEntry:
        self.calls.append(("add_weight", req.measured_on, req.weight_kg))
        if self.fail is not None:
            raise self.fail
        return WeightEntry(id=1, measured_on=d(req.measured_on), weight_kg=Decimal(70))

    async def set_workouts(self, done_on: str, count: float) -> None:
        self.calls.append(("set_workouts", done_on, count))


def service(
    repo: FakeRepo, fitness: FakeFitness | None = None, now: datetime = NOW
) -> HabitsService:
    return HabitsService(repo, fitness or FakeFitness(), MADRID, lambda: now)


async def view(
    h: Habit, values: dict[str, float], day: str = "", fitness: FakeFitness | None = None
) -> HabitWithLog:
    [row] = await service(FakeRepo([h], logs(values)), fitness).daily_view(day)
    return row


# streaks


@pytest.mark.parametrize(
    ("values", "target_min", "target_max", "expected"),
    [
        pytest.param([], 1, None, (0, 0), id="no periods"),
        pytest.param([1, 1], None, None, (0, 0), id="no target"),
        pytest.param([1, 0, 1, 1, 1], 1, None, (3, 3), id="chain"),
        pytest.param([1, 1, 0], 1, None, (2, 2), id="running period pending keeps the streak"),
        pytest.param([1, 0, 0], 1, None, (0, 1), id="missed period breaks it"),
        pytest.param([90, 65, 70], 60, 80, (2, 2), id="range"),
        pytest.param([0, 0, 1], None, 0, (0, 2), id="running period over the max breaks it"),
        pytest.param([0, 1, 0, 0], None, 0, (2, 2), id="none allowed"),
        pytest.param([3, 5, 2], None, 3, (1, 1), id="max"),
        pytest.param([6, 6, 5], 2, 4, (0, 0), id="over the range"),
    ],
)
def test_streaks(
    values: list[float],
    target_min: float | None,
    target_max: float | None,
    expected: tuple[int, int],
) -> None:
    assert streaks(values, target_min, target_max) == expected


async def test_streak_drops_without_new_logs() -> None:
    h = habit(created="2026-03-01", target_min=2)
    row = await view(h, {"2026-03-14": 2, "2026-03-15": 2, "2026-03-16": 1})
    assert (row.current_streak, row.longest_streak) == (0, 2)


async def test_clean_days_count_from_creation() -> None:
    h = habit(created="2026-03-10", target_max=0)
    row = await view(h, {})
    assert (row.current_streak, row.longest_streak) == (10, 10)
    row = await view(h, {"2026-03-16": 1})
    assert (row.current_streak, row.longest_streak) == (3, 6)
    row = await view(h, {"2026-03-19": 1})
    assert (row.current_streak, row.longest_streak) == (0, 9)


async def test_logs_before_creation_count() -> None:
    row = await view(habit(target_min=1), {"2026-03-17": 1, "2026-03-18": 1})
    assert row.current_streak == 2


async def test_streak_ignores_the_viewed_date_and_future_logs() -> None:
    h = habit(created="2026-03-17", target_max=0)
    for day in ("2026-03-17", "2026-03-25"):
        row = await view(h, {"2026-03-25": 4}, day)
        assert (row.current_streak, row.longest_streak) == (3, 3)


async def test_stored_reals_meet_a_decimal_target() -> None:
    h = habit(frequency="weekly", target_min=0.30000001192092896)
    row = await view(h, {"2026-03-17": 0.10000000149011612, "2026-03-18": 0.20000000298023224})
    assert row.current_streak == 1


# daily view


async def test_period_value_per_frequency() -> None:
    values: dict[str, float] = {
        "2026-02-28": 1,
        "2026-03-01": 2,
        "2026-03-16": 4,
        "2026-03-18": 8,
        "2026-03-23": 16,
    }
    totals = {}
    for frequency in ("daily", "weekly", "monthly"):
        row = await view(habit(frequency=frequency), values, "2026-03-18")
        assert row.log_value == 8
        totals[frequency] = row.period_value
    assert totals == {"daily": 8, "weekly": 12, "monthly": 30}


async def test_logs_stay_with_their_habit() -> None:
    repo = FakeRepo([habit(1), habit(2)], logs({"2026-03-19": 3}, habit_id=2))
    rows = await service(repo).daily_view("")
    assert [(r.id, r.log_value, r.period_value) for r in rows] == [(1, None, 0), (2, 3, 3)]


async def test_workouts_habit_reads_fitness() -> None:
    h = habit(frequency="weekly", target_min=3, source="workouts")
    days = ["2026-03-09", "2026-03-11", "2026-03-13", "2026-03-16", "2026-03-16"]
    row = await view(h, {}, "2026-03-16", FakeFitness(days=days))
    assert (row.log_value, row.period_value) == (2, 2)
    assert (row.current_streak, row.longest_streak) == (1, 1)
    assert row.weight is None


KGS = {"2026-02-24": "73.00", "2026-02-26": "71.00", "2026-03-10": "72.50", "2026-03-18": "72.00"}


async def test_weight_habit_is_the_last_weigh_in() -> None:
    h = habit(frequency="weekly", target_max=72, source="weight")
    row = await view(h, {}, "", FakeFitness(kgs=KGS))
    assert (row.log_value, row.period_value) == (None, 72)
    assert row.weight is not None
    assert (row.weight.last_kg, row.weight.measured_on) == (Decimal("72.00"), d("2026-03-18"))
    row = await view(h, {}, "2026-03-10", FakeFitness(kgs=KGS))
    assert (row.log_value, row.period_value) == (72.5, 72.5)
    assert (row.current_streak, row.longest_streak) == (1, 2)


@pytest.mark.parametrize(
    ("kgs", "target", "expected"),
    [
        pytest.param({"2026-02-24": "71"}, {"target_max": 72}, (4, 4), id="carried over"),
        pytest.param({"2026-02-24": "73"}, {"target_max": 72}, (0, 0), id="above"),
        pytest.param(
            {"2026-02-24": "71", "2026-03-17": "73"}, {"target_max": 72}, (0, 3), id="went above"
        ),
        pytest.param(
            {"2026-02-24": "71", "2026-03-17": "67"}, {"target_min": 69}, (0, 3), id="went below"
        ),
        pytest.param({"2026-03-17": "71"}, {}, (0, 0), id="no target"),
    ],
)
async def test_weight_streaks(
    kgs: dict[str, str], target: dict[str, object], expected: tuple[int, int]
) -> None:
    h = habit(created="2026-01-01", frequency="weekly", source="weight", **target)
    row = await view(h, {}, "", FakeFitness(kgs=kgs))
    assert (row.current_streak, row.longest_streak) == expected


async def test_weight_habit_without_entries() -> None:
    row = await view(habit(target_max=72, source="weight"), {})
    assert row.weight is not None
    assert (row.weight.last_kg, row.weight.measured_on) == (None, None)
    assert (row.period_value, row.current_streak, row.longest_streak) == (0, 0, 0)


# history


async def history_of(
    h: Habit,
    values: dict[str, float],
    frequency: str,
    start: str = "",
    end: str = "",
    fitness: FakeFitness | None = None,
) -> list[tuple[str, float]]:
    repo = FakeRepo([h], logs(values))
    result = await service(repo, fitness).get_history(1, frequency, start, end)
    return [(p.date.isoformat(), p.value) for p in result.data]


async def test_history_fills_missing_days_from_the_first_one_tracked() -> None:
    h = habit(created="2026-03-16")
    points = await history_of(h, {"2026-03-17": 2}, "", "2026-03-01", "2026-03-31")
    assert points == [("2026-03-16", 0), ("2026-03-17", 2), ("2026-03-18", 0), ("2026-03-19", 0)]


async def test_history_coarser_averages_the_habits_own_periods() -> None:
    h = habit(created="2026-03-09")
    values: dict[str, float] = {"2026-03-09": 7, "2026-03-10": 7, "2026-03-16": 2}
    points = await history_of(h, values, "weekly")
    assert points == [("2026-03-09", 2), ("2026-03-16", 0.5)]


async def test_history_same_or_finer_sums() -> None:
    h = habit(created="2026-03-09", frequency="weekly", source="workouts")
    fitness = FakeFitness(days=["2026-03-09", "2026-03-11", "2026-03-18"])
    assert await history_of(h, {}, "", fitness=fitness) == [("2026-03-09", 2), ("2026-03-16", 1)]
    daily = await history_of(h, {}, "daily", "2026-03-17", fitness=fitness)
    assert daily == [("2026-03-17", 0), ("2026-03-18", 1), ("2026-03-19", 0)]


async def test_history_of_weight_is_the_last_of_each_period_and_skips_gaps() -> None:
    h = habit(frequency="weekly", source="weight")
    fitness = FakeFitness(kgs={"2026-03-04": "70.00", "2026-03-02": "71.00", "2026-03-18": "69.50"})
    points = await history_of(h, {}, "", fitness=fitness)
    assert points == [("2026-03-02", 70), ("2026-03-16", 69.5)]


# router


def client(repo: FakeRepo) -> httpx.AsyncClient:
    app = create_app(CFG, ping=ping, routers=[habits.router])
    app.state.container = SimpleNamespace(
        services={AuthService: AUTH, HabitsService: service(repo)}
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def ping() -> None:
    return None


async def call(repo: FakeRepo, method: str, path: str, body: object = None) -> tuple[int, Any]:
    async with client(repo) as c:
        resp = await c.request(method, path, json=body, headers=FULL)
    return resp.status_code, resp.json() if resp.content else None


async def test_daily_view_shape() -> None:
    h = habit(target_min=0.10000000149011612)
    repo = FakeRepo([h], logs({"2026-03-19": 64.22000122070312}))
    assert await call(repo, "GET", "/habits") == (
        200,
        [
            {
                "id": 1,
                "name": "h",
                "description": None,
                "frequency": "daily",
                "target_min": 0.1,
                "target_max": None,
                "source": "manual",
                "log_value": 64.22,
                "period_value": 64.22,
                "current_streak": 1,
                "longest_streak": 1,
                "weight": None,
            }
        ],
    )


async def test_empty_daily_view() -> None:
    assert await call(FakeRepo(), "GET", "/habits") == (200, [])


async def test_needs_a_full_token() -> None:
    async with client(FakeRepo()) as c:
        assert (await c.get("/habits")).status_code == 401
        assert (await c.get("/habits", headers=SEMI)).status_code == 401


LOG = {"habit_id": 1, "date": "2026-03-18", "value": 1.5}


async def test_log() -> None:
    repo = FakeRepo([habit()])
    assert await call(repo, "POST", "/habits/log", LOG) == (204, None)
    assert repo.calls[-1] == ("upsert_log", 1, d("2026-03-18"), 1.5)


async def test_log_of_linked_habits_goes_to_fitness() -> None:
    repo = FakeRepo([habit(1, source="weight"), habit(2, source="workouts")])
    fitness = FakeFitness()
    svc = service(repo, fitness)
    await svc.log_habit(LogUpsertRequest(habit_id=1, date="2026-03-18", value=74.3))
    await svc.log_habit(LogUpsertRequest(habit_id=2, date="2026-03-18", value=2))
    assert fitness.calls == [
        ("add_weight", "2026-03-18", Decimal("74.3")),
        ("set_workouts", "2026-03-18", 2),
    ]
    assert "upsert_log" not in [c[0] for c in repo.calls]

    fitness.fail = FitnessInvalidError("weight_kg must be between 20 and 400")
    with pytest.raises(InvalidError, match="between 20 and 400"):
        await svc.log_habit(LogUpsertRequest(habit_id=1, date="2026-03-18", value=5))


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"habit_id": "abc"}, 400, "Invalid Body"),
        (LOG | {"date": "bad"}, 400, "date must be YYYY-MM-DD"),
        (LOG | {"value": -1}, 400, "value must be >= 0"),
        (LOG | {"habit_id": 9}, 404, "habit not found"),
    ],
)
async def test_log_errors(body: dict[str, object], status: int, message: str) -> None:
    repo = FakeRepo([habit(1), habit(2, source="workouts")])
    assert await call(repo, "POST", "/habits/log", body) == (status, {"error": message})
    assert "upsert_log" not in [c[0] for c in repo.calls]


async def test_create() -> None:
    repo = FakeRepo()
    status, body = await call(repo, "POST", "/habits", {"name": " Read ", "frequency": None})
    assert (status, body["name"], body["frequency"], body["source"]) == (
        201,
        "Read",
        "daily",
        "manual",
    )
    assert repo.calls == [("create", "Read", None, "daily", None, None)]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({}, "name is required"),
        ({"name": "  "}, "name is required"),
        ({"name": "ñ" * 41}, "name must be at most 40 characters"),
        ({"name": "E", "frequency": "yearly"}, "frequency must be daily, weekly, or monthly"),
        ({"name": "E", "target_min": -1}, "target_min must be >= 0"),
        ({"name": "E", "target_max": -0.5}, "target_max must be >= 0"),
        ({"name": "E", "target_min": 10, "target_max": 5}, "target_min must be <= target_max"),
    ],
)
async def test_create_validation(body: dict[str, object], message: str) -> None:
    repo = FakeRepo()
    assert await call(repo, "POST", "/habits", body) == (400, {"error": message})
    assert repo.calls == []


async def test_update() -> None:
    repo = FakeRepo([habit(7)])
    body = {"name": "Run", "frequency": "weekly", "target_max": 0}
    status, _ = await call(repo, "PUT", "/habits/7", body)
    assert status == 200
    assert repo.calls[0] == ("update", 7, "Run", None, "weekly", None, 0)


@pytest.mark.parametrize(
    ("path", "body", "status", "message"),
    [
        ("/habits/abc", {"name": "E", "frequency": "daily"}, 400, "invalid habit id"),
        ("/habits/log", {"name": "E", "frequency": "daily"}, 400, "invalid habit id"),
        ("/habits/1", {"name": "E"}, 400, "frequency must be daily, weekly, or monthly"),
        ("/habits/9", {"name": "E", "frequency": "daily"}, 404, "habit not found"),
    ],
)
async def test_update_errors(path: str, body: object, status: int, message: str) -> None:
    assert await call(FakeRepo([habit()]), "PUT", path, body) == (status, {"error": message})


async def test_delete() -> None:
    assert await call(FakeRepo([habit()]), "DELETE", "/habits/1") == (204, None)
    assert await call(FakeRepo(), "DELETE", "/habits/1") == (404, {"error": "habit not found"})


async def test_history_response() -> None:
    repo = FakeRepo([habit(created="2026-03-18", frequency="weekly")], logs({"2026-03-18": 2}))
    path = "/habits/1/history?start_at=2026-03-01&end_at=2026-03-19"
    assert await call(repo, "GET", path) == (
        200,
        {
            "start_at": "2026-02-23",
            "end_at": "2026-03-23",
            "data": [{"date": "2026-03-16", "value": 2}],
        },
    )


@pytest.mark.parametrize(
    ("path", "status", "message"),
    [
        ("/habits?date=2026-02-30", 400, "date must be YYYY-MM-DD"),
        ("/habits/x/history", 400, "invalid habit id"),
        ("/habits/9/history", 404, "habit not found"),
        (
            "/habits/1/history?frequency=yearly",
            400,
            "frequency must be daily, weekly, or monthly",
        ),
        ("/habits/1/history?start_at=bad", 400, "invalid start_at date"),
        ("/habits/1/history?end_at=bad", 400, "invalid end_at date"),
    ],
)
async def test_read_errors(path: str, status: int, message: str) -> None:
    assert await call(FakeRepo([habit()]), "GET", path) == (status, {"error": message})


@pytest.mark.parametrize(
    ("method", "path", "body", "message"),
    [
        ("GET", "/habits", None, "Failed to get daily habits"),
        ("POST", "/habits", {"name": "E"}, "Failed to create habit"),
        ("POST", "/habits/log", LOG, "Failed to log habit"),
        ("PUT", "/habits/1", {"name": "E", "frequency": "daily"}, "Failed to update habit"),
        ("DELETE", "/habits/1", None, "Failed to delete habit"),
        ("GET", "/habits/1/history", None, "Failed to get habit history"),
    ],
)
async def test_repository_failures(method: str, path: str, body: object, message: str) -> None:
    repo = FakeRepo([habit()], fail=RuntimeError("db"))
    assert await call(repo, method, path, body) == (500, {"error": message})
