# Habits

Habits with a daily, weekly or monthly target, and their streaks. The rules are in
[business_logic/habits.md](../business_logic/habits.md).

**Auth:** full token only.

### Habit

| Field         | Type           | Notes                                                              |
|---------------|----------------|--------------------------------------------------------------------|
| `id`          | integer        | Server-assigned.                                                   |
| `name`        | string         | Required, up to 40 characters.                                     |
| `description` | string \| null |                                                                    |
| `frequency`   | string         | `daily`, `weekly` or `monthly`.                                    |
| `target_min`  | number \| null | At least this much per period, 0 or more.                          |
| `target_max`  | number \| null | At most this much per period, 0 or more. `0` means "never".        |
| `source`      | string         | `manual`, or `weight` / `workouts` while [fitness](fitness.md#settings) links it. Read only. |
| `created_at`  | string         | RFC 3339. Only in the create and update responses.                 |

---

## Habits for a day

- **Method:** `GET`
- **Endpoint:** `/habits?date=2026-12-31`. `date` defaults to today.
- **Success:** `200 OK`, `[]` without habits.
  ```json
  [{
    "id": 1, "name": "Weight", "description": null, "frequency": "weekly",
    "target_min": null, "target_max": 72, "source": "weight",
    "log_value": null, "period_value": 70, "current_streak": 4, "longest_streak": 9,
    "weight": { "last_kg": "70.00", "measured_on": "2026-12-28" }
  }]
  ```
- **Notes:**
  - `log_value` is what was logged on `date` (`null` if nothing); `period_value` is the total of
    the day, week or month `date` falls in. For `weight` they are kilos: the weigh-in of `date`,
    and the last one up to it (`0` before the first).
  - Streaks are always as of today, whatever `date` is.
  - `weight` is `null` unless `source` is `weight`; it holds the last weigh-in up to `date`.
- **Errors:** `400 date must be YYYY-MM-DD`.

## Log a value

- **Method:** `POST`
- **Endpoint:** `/habits/log`
- **Body:** `{ "habit_id": 3, "date": "2026-12-31", "value": 2 }`. The value is absolute and
  replaces the one of that day. A habit linked in fitness writes there: `value` is the kilos of
  that day's weigh-in, or its number of sessions (extra ones are added, the newest removed).
- **Success:** `204 No Content`.
- **Errors:** `400` — `date must be YYYY-MM-DD`, `value must be >= 0`. For a linked habit also
  `weight_kg must be between 20 and 400`, `sessions must be a whole number up to 10`, and
  `measured_on` or `done_on cannot be in the future`. `404 habit not found`.

## Create

- **Method:** `POST`
- **Endpoint:** `/habits`
- **Body:** `{ "name": "Teeth", "description": null, "frequency": "daily", "target_min": 2,
  "target_max": null }`. Only `name` is required; `frequency` defaults to `daily`.
- **Success:** `201 Created` with the habit.
- **Errors:** `400` — `name is required`, `name must be at most 40 characters`, `frequency must be
  daily, weekly, or monthly`, `target_min must be >= 0`, `target_max must be >= 0`, `target_min
  must be <= target_max`.

## Update

- **Method:** `PUT`
- **Endpoint:** `/habits/{id}`
- **Body:** like create. Replaces every field: a target left out is cleared.
  `frequency` is required.
- **Success:** `200 OK` with the habit. **Errors:** as create, plus `404 habit not found`.

## Delete

- **Method:** `DELETE`
- **Endpoint:** `/habits/{id}`
- **Success:** `204 No Content`; its logs go with it. **Errors:** `404 habit not found`.

## History

- **Method:** `GET`
- **Endpoint:** `/habits/{id}/history?frequency=weekly&start_at=2026-10-01&end_at=2026-12-31`
- **Query:** all optional. `frequency` defaults to the habit's own; the range to the last month
  (daily), 12 weeks (weekly) or 12 months (monthly), and is widened to whole periods.
- **Success:** `200 { "start_at", "end_at", "data": [{ "date", "value" }] }`, `date` being the
  start of the period. What `value` holds is in the business rules.
- **Errors:** `400` — `frequency must be daily, weekly, or monthly`, `invalid start_at date`,
  `invalid end_at date`. `404 habit not found`.
