import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import NamedTuple, Protocol
from zoneinfo import ZoneInfo

from gv_api import history
from gv_api.core.dates import Clock, parse_day, today_in, utcnow
from gv_api.core.encoding import real_number
from gv_api.fitness.errors import InvalidError as FitnessInvalidError
from gv_api.fitness.schemas import CreateWeightRequest, WeightEntry, Workout
from gv_api.habits.errors import InvalidError
from gv_api.habits.schemas import (
    CreateHabitRequest,
    Habit,
    HabitLog,
    HabitWeight,
    HabitWithLog,
    LogUpsertRequest,
    UpdateHabitRequest,
)

FREQUENCIES = ("daily", "weekly", "monthly")
MANUAL, WEIGHT, WORKOUTS = "manual", "weight", "workouts"
MAX_NAME = 40


class Repository(Protocol):
    async def list_habits(self) -> list[Habit]: ...
    async def get_habit(self, id: int) -> Habit: ...
    async def create_habit(
        self,
        name: str,
        description: str | None,
        frequency: str,
        target_min: float | None,
        target_max: float | None,
    ) -> Habit: ...
    async def update_habit(
        self,
        id: int,
        name: str,
        description: str | None,
        frequency: str,
        target_min: float | None,
        target_max: float | None,
    ) -> Habit: ...
    async def delete_habit(self, id: int) -> None: ...
    async def list_logs(self, habit_id: int | None = None) -> list[HabitLog]: ...
    async def upsert_log(self, habit_id: int, day: date, value: float) -> None: ...


class Fitness(Protocol):
    async def weights(self) -> list[WeightEntry]: ...
    async def workouts(self) -> list[Workout]: ...
    async def add_weight(self, req: CreateWeightRequest) -> WeightEntry: ...
    async def set_workouts(self, done_on: str, count: float) -> None: ...


class Entry(NamedTuple):
    day: date
    value: float


def is_met(value: float, target_min: float | None, target_max: float | None) -> bool:
    return (target_min is None or value >= real_number(target_min)) and (
        target_max is None or value <= real_number(target_max)
    )


def period_values(
    entries: Sequence[Entry], frequency: str, start: date, end: date
) -> dict[date, float]:
    totals: dict[date, float] = {}
    period = history.period_start(start, frequency)
    while period <= end:
        totals[period] = 0
        period = history.next_period_start(period, frequency)
    for entry in entries:
        period = history.period_start(entry.day, frequency)
        if period in totals and entry.day <= end:
            totals[period] += entry.value
    return {day: real_number(total) for day, total in totals.items()}


def streaks(
    values: Sequence[float],
    target_min: float | None,
    target_max: float | None,
    adds_up: bool = True,
) -> tuple[int, int]:
    if not values or (target_min is None and target_max is None):
        return 0, 0
    run = longest = 0
    for value in values[:-1]:
        run = run + 1 if is_met(value, target_min, target_max) else 0
        longest = max(longest, run)
    running = values[-1]
    if is_met(running, target_min, target_max):
        run += 1
    elif not adds_up or (target_max is not None and running > real_number(target_max)):
        run = 0
    return run, max(longest, run)


def last_weights(
    weights: Sequence[WeightEntry], frequency: str, start: date, end: date
) -> dict[date, float]:
    return {
        history.period_start(w.measured_on, frequency): float(w.weight_kg)
        for w in sorted(weights, key=lambda w: w.measured_on)
        if start <= w.measured_on <= end
    }


def carried_weights(weights: Sequence[WeightEntry], frequency: str, end: date) -> list[float]:
    known = last_weights(weights, frequency, date.min, end)
    if not known:
        return []
    values: list[float] = []
    period = min(known)
    while period <= end:
        values.append(known[period] if period in known else values[-1])
        period = history.next_period_start(period, frequency)
    return values


def value_history(
    entries: Sequence[Entry],
    own_frequency: str,
    frequency: str,
    since: date,
    start: date,
    end: date,
) -> list[history.Point]:
    first = max(start, history.period_start(since, frequency))
    if FREQUENCIES.index(frequency) <= FREQUENCIES.index(own_frequency):
        totals = period_values(entries, frequency, first, end)
        return [history.Point(date=day, value=total) for day, total in totals.items()]
    buckets: dict[date, list[float]] = defaultdict(list)
    for day, total in period_values(entries, own_frequency, since, end).items():
        bucket = history.period_start(day, frequency)
        if bucket >= first:
            buckets[bucket].append(total)
    return [
        history.Point(date=day, value=round(sum(totals) / len(totals), 2))
        for day, totals in buckets.items()
    ]


def _check_target(name: str, target: float | None) -> None:
    if target is not None and not (math.isfinite(target) and target >= 0):
        raise InvalidError(f"{name} must be >= 0")


def _habit_fields(
    req: UpdateHabitRequest,
) -> tuple[str, str | None, str, float | None, float | None]:
    name = req.name.strip()
    if not name:
        raise InvalidError("name is required")
    if len(name) > MAX_NAME:
        raise InvalidError(f"name must be at most {MAX_NAME} characters")
    if req.frequency not in FREQUENCIES:
        raise InvalidError("frequency must be daily, weekly, or monthly")
    _check_target("target_min", req.target_min)
    _check_target("target_max", req.target_max)
    if (
        req.target_min is not None
        and req.target_max is not None
        and req.target_min > req.target_max
    ):
        raise InvalidError("target_min must be <= target_max")
    return name, req.description, req.frequency, req.target_min, req.target_max


class HabitsService:
    def __init__(
        self, repo: Repository, fitness: Fitness, loc: ZoneInfo, now: Clock = utcnow
    ) -> None:
        self._repo = repo
        self._fitness = fitness
        self._loc = loc
        self._now = now

    def _today(self) -> date:
        return today_in(self._loc, self._now)

    def _since(self, habit: Habit, entries: Sequence[Entry]) -> date:
        created = habit.created_at.astimezone(self._loc).date()
        return min([created, *(e.day for e in entries)])

    @staticmethod
    def _entries(
        source: str,
        logs: Sequence[HabitLog],
        weights: Sequence[WeightEntry],
        workouts: Sequence[Workout],
    ) -> list[Entry]:
        if source == WEIGHT:
            return [Entry(w.measured_on, float(w.weight_kg)) for w in weights]
        if source == WORKOUTS:
            return [Entry(w.done_on, 1) for w in workouts]
        return [Entry(log.log_date, log.value) for log in logs]

    def _view(
        self, habit: Habit, entries: Sequence[Entry], weights: Sequence[WeightEntry], day: date
    ) -> HabitWithLog:
        today = self._today()
        logged = [e.value for e in entries if e.day == day]
        weight = None
        if habit.source == WEIGHT:
            last = max(
                (w for w in weights if w.measured_on <= day),
                key=lambda w: w.measured_on,
                default=None,
            )
            weight = HabitWeight(
                last_kg=last.weight_kg if last else None,
                measured_on=last.measured_on if last else None,
            )
            values = carried_weights(weights, habit.frequency, today)
            period_value = float(last.weight_kg) if last else 0
        else:
            since = self._since(habit, entries)
            values = list(period_values(entries, habit.frequency, since, today).values())
            start = history.period_start(day, habit.frequency)
            end = history.next_period_start(start, habit.frequency)
            period_value = sum(e.value for e in entries if start <= e.day < end)
        current, longest = streaks(
            values, habit.target_min, habit.target_max, adds_up=habit.source != WEIGHT
        )
        return HabitWithLog(
            id=habit.id,
            name=habit.name,
            description=habit.description,
            frequency=habit.frequency,
            target_min=habit.target_min,
            target_max=habit.target_max,
            source=habit.source,
            log_value=sum(logged) if logged else None,
            period_value=period_value,
            current_streak=current,
            longest_streak=longest,
            weight=weight,
        )

    async def daily_view(self, raw_date: str) -> list[HabitWithLog]:
        day = self._today()
        if raw_date:
            try:
                day = parse_day(raw_date)
            except ValueError:
                raise InvalidError("date must be YYYY-MM-DD") from None
        habits = await self._repo.list_habits()
        logs: dict[int, list[HabitLog]] = defaultdict(list)
        for log in await self._repo.list_logs():
            logs[log.habit_id].append(log)
        sources = {h.source for h in habits}
        weights = await self._fitness.weights() if WEIGHT in sources else []
        workouts = await self._fitness.workouts() if WORKOUTS in sources else []
        return [
            self._view(h, self._entries(h.source, logs[h.id], weights, workouts), weights, day)
            for h in habits
        ]

    async def log_habit(self, req: LogUpsertRequest) -> None:
        try:
            day = parse_day(req.date)
        except ValueError:
            raise InvalidError("date must be YYYY-MM-DD") from None
        if not (math.isfinite(req.value) and req.value >= 0):
            raise InvalidError("value must be >= 0")
        habit = await self._repo.get_habit(req.habit_id)
        try:
            if habit.source == WEIGHT:
                kg = Decimal(str(req.value))
                await self._fitness.add_weight(
                    CreateWeightRequest(measured_on=req.date, weight_kg=kg)
                )
            elif habit.source == WORKOUTS:
                await self._fitness.set_workouts(req.date, req.value)
            else:
                await self._repo.upsert_log(req.habit_id, day, req.value)
        except FitnessInvalidError as err:
            raise InvalidError(str(err)) from None

    async def create_habit(self, req: CreateHabitRequest) -> Habit:
        return await self._repo.create_habit(*_habit_fields(req))

    async def update_habit(self, id: int, req: UpdateHabitRequest) -> Habit:
        return await self._repo.update_habit(id, *_habit_fields(req))

    async def delete_habit(self, id: int) -> None:
        await self._repo.delete_habit(id)

    async def get_history(
        self, id: int, frequency: str, start_at: str, end_at: str
    ) -> history.Response:
        if frequency and frequency not in FREQUENCIES:
            raise InvalidError("frequency must be daily, weekly, or monthly")
        habit = await self._repo.get_habit(id)
        frequency = frequency or habit.frequency
        try:
            start, end = history.parse_date_range(self._loc, frequency, start_at, end_at, self._now)
        except ValueError as err:
            raise InvalidError(str(err)) from None
        last = min(end, self._today())
        if habit.source == WEIGHT:
            kgs = last_weights(await self._fitness.weights(), frequency, start, last)
            data = [history.Point(date=day, value=kg) for day, kg in kgs.items()]
        else:
            logs = await self._repo.list_logs(id) if habit.source == MANUAL else []
            workouts = await self._fitness.workouts() if habit.source == WORKOUTS else []
            entries = self._entries(habit.source, logs, [], workouts)
            since = self._since(habit, entries)
            data = value_history(entries, habit.frequency, frequency, since, start, last)
        return history.Response(start_at=start, end_at=end, data=data)
