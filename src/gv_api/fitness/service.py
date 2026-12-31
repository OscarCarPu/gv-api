from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol
from zoneinfo import ZoneInfo

from gv_api.core.dates import Clock, parse_day, today_in, utcnow
from gv_api.fitness.errors import InvalidError, NotFoundError
from gv_api.fitness.schemas import (
    CreateExerciseRequest,
    CreateLiftRequest,
    CreateWeightRequest,
    CreateWorkoutRequest,
    Exercise,
    ExerciseInfo,
    Lift,
    LinkedHabits,
    LinkedTask,
    Overview,
    Settings,
    UpdateExerciseRequest,
    UpdateSettingsRequest,
    WeekCompliance,
    WeightEntry,
    WeightStats,
    Workout,
    WorkoutStats,
)
from gv_api.tasks.errors import NotFoundError as TaskNotFoundError

GOAL_KG = Decimal("65.00")
WEEKLY_TARGET = 3
WEEKS_SHOWN = 12
COMPLIANCE_WEEKS = 4
ROUTINES = ("A", "B", "C")
MIN_KG, MAX_KG = Decimal(20), Decimal(400)
MAX_COMMENT = 500
MAX_LIFT_KG = Decimal(1000)
MAX_NAME, MAX_REPS, MAX_NOTES = 100, 50, 300

_KG = Decimal("0.01")
_PCT = Decimal("0.1")


class Repository(Protocol):
    async def list_weights(self) -> list[WeightEntry]: ...
    async def upsert_weight(self, measured_on: date, weight_kg: Decimal) -> WeightEntry: ...
    async def delete_weight(self, id: int) -> None: ...
    async def list_workouts(self) -> list[Workout]: ...
    async def create_workout(
        self, done_on: date, routine: str, task_id: int | None, comment: str
    ) -> Workout: ...
    async def delete_workout(self, id: int) -> None: ...
    async def get_task_id(self) -> int | None: ...
    async def get_linked_habits(self) -> LinkedHabits: ...
    async def set_links(self, links: Mapping[str, int | None]) -> None: ...
    async def list_exercises(self) -> list[ExerciseInfo]: ...
    async def create_exercise(
        self, routine: str, name: str, reps: str, notes: str
    ) -> ExerciseInfo: ...
    async def update_exercise(self, id: int, name: str, reps: str, notes: str) -> ExerciseInfo: ...
    async def delete_exercise(self, id: int) -> None: ...
    async def list_lifts(self) -> list[Lift]: ...
    async def upsert_lift(self, exercise_id: int, lifted_on: date, weight_kg: Decimal) -> Lift: ...
    async def delete_lift(self, id: int) -> None: ...


class Task(Protocol):
    @property
    def id(self) -> int: ...
    @property
    def name(self) -> str: ...
    @property
    def task_type(self) -> str: ...
    @property
    def project_name(self) -> str | None: ...


class TaskLookup(Protocol):
    async def get_task(self, id: int) -> Task: ...


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def next_routine(log: list[Workout]) -> str:
    if not log:
        return ROUTINES[0]
    return ROUTINES[(ROUTINES.index(log[0].routine) + 1) % len(ROUTINES)]


def weight_stats(entries: list[WeightEntry]) -> WeightStats:
    if not entries:
        return WeightStats(goal_kg=GOAL_KG)
    start, current = entries[0].weight_kg, entries[-1].weight_kg
    progress = None
    if start > GOAL_KG:
        pct = (start - current) / (start - GOAL_KG) * 100
        progress = min(Decimal(100), max(Decimal(0), pct)).quantize(_PCT)
    return WeightStats(
        goal_kg=GOAL_KG,
        start_kg=start,
        current_kg=current,
        lowest_kg=min(e.weight_kg for e in entries),
        lost_kg=(start - current).quantize(_KG),
        remaining_kg=max(Decimal(0), current - GOAL_KG).quantize(_KG),
        progress_pct=progress,
    )


def weeks(log: list[Workout], today: date) -> list[WeekCompliance]:
    first = week_start(today) - timedelta(weeks=WEEKS_SHOWN - 1)
    done = dict.fromkeys((first + timedelta(weeks=i) for i in range(WEEKS_SHOWN)), 0)
    for w in log:
        start = week_start(w.done_on)
        if start in done:
            done[start] += 1
    return [WeekCompliance(week_start=d, done=n, target=WEEKLY_TARGET) for d, n in done.items()]


def workout_stats(log: list[Workout], series: list[WeekCompliance], today: date) -> WorkoutStats:
    current = series[-1]
    complete = series[-1 - COMPLIANCE_WEEKS : -1]
    met = sum(min(w.done, w.target) for w in complete)
    compliance = (Decimal(met) / (len(complete) * WEEKLY_TARGET) * 100).quantize(_PCT)
    # The running week only adds to the streak once it is met; it never breaks it.
    streak = 1 if current.done >= WEEKLY_TARGET else 0
    for week in reversed(series[:-1]):
        if week.done < week.target:
            break
        streak += 1
    by_routine = dict.fromkeys(ROUTINES, 0)
    for w in log:
        by_routine[w.routine] += 1
    return WorkoutStats(
        total=len(log),
        this_week=current.done,
        this_month=sum(
            1 for w in log if (w.done_on.year, w.done_on.month) == (today.year, today.month)
        ),
        by_routine=by_routine,
        next_routine=next_routine(log),
        compliance_pct=compliance,
        streak_weeks=streak,
    )


def with_lifts(infos: list[ExerciseInfo], all_lifts: list[Lift]) -> list[Exercise]:
    by_exercise: dict[int, list[Lift]] = {}
    for lift in sorted(all_lifts, key=lambda lf: (lf.lifted_on, lf.id)):
        by_exercise.setdefault(lift.exercise_id, []).append(lift)
    out = []
    for info in infos:
        own = by_exercise.get(info.id, [])
        out.append(
            Exercise(
                **info.model_dump(),
                last_kg=own[-1].weight_kg if own else None,
                best_kg=max(lf.weight_kg for lf in own) if own else None,
                lifts=own,
            )
        )
    return out


def _exercise_fields(name: str, reps: str, notes: str) -> tuple[str, str, str]:
    name, reps, notes = name.strip(), reps.strip(), notes.strip()
    if not name:
        raise InvalidError("name is required")
    if len(name) > MAX_NAME:
        raise InvalidError("name too long")
    if len(reps) > MAX_REPS:
        raise InvalidError("reps too long")
    if len(notes) > MAX_NOTES:
        raise InvalidError("notes too long")
    return name, reps, notes


class FitnessService:
    def __init__(
        self, repo: Repository, tasks: TaskLookup, loc: ZoneInfo, now: Clock = utcnow
    ) -> None:
        self._repo = repo
        self._tasks = tasks
        self._loc = loc
        self._now = now

    def _today(self) -> date:
        return today_in(self._loc, self._now)

    def _day(self, raw: str, field: str) -> date:
        if not raw:
            return self._today()
        try:
            day = parse_day(raw)
        except ValueError:
            raise InvalidError(f"{field} must be YYYY-MM-DD") from None
        if day > self._today():
            raise InvalidError(f"{field} cannot be in the future")
        return day

    async def _linked_task(self) -> LinkedTask | None:
        task_id = await self._repo.get_task_id()
        if task_id is None:
            return None
        try:
            task = await self._tasks.get_task(task_id)
        except TaskNotFoundError:
            return None
        return LinkedTask(
            id=task.id, name=task.name, task_type=task.task_type, project_name=task.project_name
        )

    async def overview(self) -> Overview:
        today = self._today()
        entries = await self._repo.list_weights()
        log = await self._repo.list_workouts()
        series = weeks(log, today)
        linked = await self._repo.get_linked_habits()
        return Overview(
            weekly_target=WEEKLY_TARGET,
            task=await self._linked_task(),
            workout_habit=linked.workout_habit,
            weight_habit=linked.weight_habit,
            weight=weight_stats(entries),
            workouts=workout_stats(log, series, today),
            weeks=series,
            weights=entries,
            log=log,
            exercises=with_lifts(await self._repo.list_exercises(), await self._repo.list_lifts()),
        )

    async def weights(self) -> list[WeightEntry]:
        return await self._repo.list_weights()

    async def workouts(self) -> list[Workout]:
        return await self._repo.list_workouts()

    async def add_weight(self, req: CreateWeightRequest) -> WeightEntry:
        if req.weight_kg is None:
            raise InvalidError("weight_kg is required")
        kg = req.weight_kg.quantize(_KG)
        if not MIN_KG < kg < MAX_KG:
            raise InvalidError(f"weight_kg must be between {MIN_KG} and {MAX_KG}")
        return await self._repo.upsert_weight(self._day(req.measured_on, "measured_on"), kg)

    async def delete_weight(self, id: int) -> None:
        await self._repo.delete_weight(id)

    async def add_workout(self, req: CreateWorkoutRequest) -> Workout:
        routine = req.routine.strip().upper()
        if routine not in ROUTINES:
            raise InvalidError("routine must be A, B or C")
        comment = req.comment.strip()
        if len(comment) > MAX_COMMENT:
            raise InvalidError("comment too long")
        done_on = self._day(req.done_on, "done_on")
        task_id = await self._repo.get_task_id()
        return await self._repo.create_workout(done_on, routine, task_id, comment)

    async def delete_workout(self, id: int) -> None:
        await self._repo.delete_workout(id)

    async def settings(self) -> Settings:
        linked = await self._repo.get_linked_habits()
        return Settings(
            task=await self._linked_task(),
            workout_habit=linked.workout_habit,
            weight_habit=linked.weight_habit,
        )

    async def update_settings(self, req: UpdateSettingsRequest) -> Settings:
        if req.task_id is not None:
            try:
                await self._tasks.get_task(req.task_id)
            except TaskNotFoundError:
                raise InvalidError("task not found") from None
        links = req.model_dump(exclude_unset=True)
        if not links:
            return await self.settings()
        linked = await self._repo.get_linked_habits()
        workout = linked.workout_habit.id if linked.workout_habit else None
        weight = linked.weight_habit.id if linked.weight_habit else None
        workout = links.get("workout_habit_id", workout)
        if workout is not None and workout == links.get("weight_habit_id", weight):
            raise InvalidError("a habit cannot follow both workouts and weight")
        try:
            await self._repo.set_links(links)
        except NotFoundError:
            raise InvalidError("habit not found") from None
        return await self.settings()

    async def add_exercise(self, req: CreateExerciseRequest) -> ExerciseInfo:
        routine = req.routine.strip().upper()
        if routine not in ROUTINES:
            raise InvalidError("routine must be A, B or C")
        name, reps, notes = _exercise_fields(req.name, req.reps, req.notes)
        return await self._repo.create_exercise(routine, name, reps, notes)

    async def update_exercise(self, id: int, req: UpdateExerciseRequest) -> ExerciseInfo:
        name, reps, notes = _exercise_fields(req.name, req.reps, req.notes)
        return await self._repo.update_exercise(id, name, reps, notes)

    async def delete_exercise(self, id: int) -> None:
        await self._repo.delete_exercise(id)

    async def add_lift(self, exercise_id: int, req: CreateLiftRequest) -> Lift:
        if req.weight_kg is None:
            raise InvalidError("weight_kg is required")
        kg = req.weight_kg.quantize(_KG)
        if not Decimal(0) <= kg < MAX_LIFT_KG:
            raise InvalidError(f"weight_kg must be at least 0 and under {MAX_LIFT_KG}")
        day = self._day(req.lifted_on, "lifted_on")
        return await self._repo.upsert_lift(exercise_id, day, kg)

    async def delete_lift(self, id: int) -> None:
        await self._repo.delete_lift(id)
