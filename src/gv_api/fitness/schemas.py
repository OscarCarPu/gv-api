from decimal import Decimal

from gv_api.core.encoding import ApiModel, Day, Money
from gv_api.core.http import Body, Int32


class WeightEntry(ApiModel):
    id: int
    measured_on: Day
    weight_kg: Money


class Workout(ApiModel):
    id: int
    done_on: Day
    routine: str
    task_id: int | None = None
    comment: str


class LinkedTask(ApiModel):
    id: int
    name: str
    task_type: str
    project_name: str | None = None


class LinkedHabit(ApiModel):
    id: int
    name: str


class LinkedHabits(ApiModel):
    workout_habit: LinkedHabit | None = None
    weight_habit: LinkedHabit | None = None


class Settings(LinkedHabits):
    task: LinkedTask | None = None


class WeekCompliance(ApiModel):
    week_start: Day
    done: int
    target: int


class WeightStats(ApiModel):
    goal_kg: Money
    start_kg: Money | None = None
    current_kg: Money | None = None
    lowest_kg: Money | None = None
    lost_kg: Money | None = None
    remaining_kg: Money | None = None
    progress_pct: Money | None = None


class WorkoutStats(ApiModel):
    total: int
    this_week: int
    this_month: int
    by_routine: dict[str, int]
    next_routine: str
    compliance_pct: Money
    streak_weeks: int


class Lift(ApiModel):
    id: int
    exercise_id: int
    lifted_on: Day
    weight_kg: Money


class ExerciseInfo(ApiModel):
    id: int
    routine: str
    position: int
    name: str
    reps: str
    notes: str


class Exercise(ExerciseInfo):
    last_kg: Money | None = None
    best_kg: Money | None = None
    lifts: list[Lift]


class Overview(LinkedHabits):
    weekly_target: int
    task: LinkedTask | None = None
    weight: WeightStats
    workouts: WorkoutStats
    weeks: list[WeekCompliance]
    weights: list[WeightEntry]
    log: list[Workout]
    exercises: list[Exercise]


class CreateWeightRequest(Body):
    measured_on: str = ""  # YYYY-MM-DD, today when empty
    weight_kg: Decimal | None = None


class CreateWorkoutRequest(Body):
    done_on: str = ""  # YYYY-MM-DD, today when empty
    routine: str = ""
    comment: str = ""


class UpdateSettingsRequest(Body):
    # null unlinks; a field left out keeps its link.
    task_id: Int32 | None = None
    workout_habit_id: Int32 | None = None
    weight_habit_id: Int32 | None = None


class CreateExerciseRequest(Body):
    routine: str = ""
    name: str = ""
    reps: str = ""
    notes: str = ""


class UpdateExerciseRequest(Body):
    name: str = ""
    reps: str = ""
    notes: str = ""


class CreateLiftRequest(Body):
    lifted_on: str = ""  # YYYY-MM-DD, today when empty
    weight_kg: Decimal | None = None
