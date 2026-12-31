# Habits data model

### habits

| Column | Type | Notes |
|---|---|---|
| `id` | serial | |
| `name` | varchar(40) | |
| `description` | text | Nullable. |
| `frequency` | text | `daily`, `weekly` or `monthly`. |
| `target_min`, `target_max` | real | Nullable, 0 or more, `target_min <= target_max`. |
| `created_at` | timestamptz | Streaks count from here at the latest. |

### habit_logs

| Column | Type | Notes |
|---|---|---|
| `habit_id` | integer | FK → `habits.id`, `ON DELETE CASCADE`. |
| `log_date` | date | |
| `value` | real | 0 or more. |

Primary key `(habit_id, log_date)`.

### fitness_settings

| Column | Type | Notes |
|---|---|---|
| `workout_habit_id`, `weight_habit_id` | integer | FK → `habits.id`, `ON DELETE SET NULL`. Nullable and never the same habit. |
