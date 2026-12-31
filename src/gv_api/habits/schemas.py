from gv_api.core.encoding import ApiModel, Day, Money, Real, Timestamp
from gv_api.core.http import Body, Int32


class Habit(ApiModel):
    id: int
    name: str
    description: str | None = None
    frequency: str
    target_min: Real | None = None
    target_max: Real | None = None
    source: str
    created_at: Timestamp


class HabitLog(ApiModel):
    habit_id: int
    log_date: Day
    value: Real


class HabitWeight(ApiModel):
    last_kg: Money | None = None
    measured_on: Day | None = None
    goal_kg: Money


class HabitWithLog(ApiModel):
    id: int
    name: str
    description: str | None = None
    frequency: str
    target_min: Real | None = None
    target_max: Real | None = None
    source: str
    log_value: Real | None = None
    period_value: Real
    current_streak: int
    longest_streak: int
    weight: HabitWeight | None = None


class LogUpsertRequest(Body):
    habit_id: Int32 = 0
    date: str = ""
    value: float = 0


class UpdateHabitRequest(Body):
    name: str = ""
    description: str | None = None
    frequency: str = ""
    target_min: float | None = None
    target_max: float | None = None


class CreateHabitRequest(UpdateHabitRequest):
    frequency: str = "daily"
