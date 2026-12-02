# Fitness

Weight loss tracking: a weight log, a log of workout sessions (routines A, B and C), the task
sessions are linked to, and the stats the web page shows. The routines' content is static and
lives in gv-web; the API only knows their letters.

**Auth:** full token only.

Constants (in `fitness/service.py`): goal weight **65 kg**, weekly target **3 sessions**, 12
weeks in the compliance series, compliance over the last 4 complete weeks. Days are in the
service's zone (`TZ`); weeks start on Monday.

### Weight entry

| Field         | Type    | Notes                                         |
|---------------|---------|-----------------------------------------------|
| `id`          | integer | Server-assigned.                              |
| `measured_on` | string  | `YYYY-MM-DD`. One entry per day.              |
| `weight_kg`   | string  | `NUMERIC(5,2)`, e.g. `"74.30"`.               |

### Workout

| Field     | Type            | Notes                                                    |
|-----------|-----------------|----------------------------------------------------------|
| `id`      | integer         | Server-assigned.                                         |
| `done_on` | string          | `YYYY-MM-DD`.                                            |
| `routine` | string          | `A`, `B` or `C`.                                         |
| `task_id` | integer \| null | The linked task when the session was logged. Deleting the task sets it to null. |
| `comment` | string          | Up to 500 chars, defaults to `""`.                       |

---

## Overview

- **Method:** `GET`
- **Endpoint:** `/fitness`
- **Description:** Everything the page needs in one call.
- **Success Response:** `200 OK`
  ```json
  {
    "weekly_target": 3,
    "task": { "id": 12, "name": "Exercise", "task_type": "continuous", "project_name": "Health" },
    "weight": {
      "goal_kg": "65.00",
      "start_kg": "78.40", "current_kg": "75.00", "lowest_kg": "74.70",
      "lost_kg": "3.40", "remaining_kg": "10.00", "progress_pct": "25.4"
    },
    "workouts": {
      "total": 27, "this_week": 1, "this_month": 1,
      "by_routine": { "A": 9, "B": 9, "C": 9 },
      "next_routine": "B", "compliance_pct": "91.7", "streak_weeks": 2
    },
    "weeks": [{ "week_start": "2026-11-30", "done": 1, "target": 3 }],
    "weights": [{ "id": 1, "measured_on": "2026-09-14", "weight_kg": "78.40" }],
    "log": [{ "id": 27, "done_on": "2026-12-01", "routine": "A", "task_id": 12, "comment": "" }]
  }
  ```
- **Notes:**
  - `weights` oldest first; `log` newest first.
  - `start_kg` is the first entry and `current_kg` the last. All weight stats are `null`
    without entries. `lost_kg` is negative after a gain; `remaining_kg` never goes below 0.
  - `progress_pct` is how far `current_kg` has come from `start_kg` to the goal, clamped to
    0–100; `null` when the start is already at or below the goal.
  - `next_routine` follows the latest session in the rotation A → B → C → A (`A` without any).
  - `weeks` is the last 12 weeks, the running one last. `compliance_pct` counts each of the
    last 4 complete weeks up to the target (a fourth session does not make up for a missed
    week). `streak_weeks` counts consecutive complete weeks that met the target; the running
    week adds one once met and never breaks the streak.
  - `task` is `null` when none is linked.

## Log weight

- **Method:** `POST`
- **Endpoint:** `/fitness/weights`
- **Body:** `{ "measured_on": "2026-12-02", "weight_kg": 74.3 }`. `measured_on` defaults to
  today; a second entry for the same day replaces the first.
- **Success:** `201 Created` with the entry.
- **Errors:** `400` — `weight_kg is required`, `weight_kg must be between 20 and 400`
  (exclusive), `measured_on must be YYYY-MM-DD`, `measured_on cannot be in the future`.

## Delete weight

- **Method:** `DELETE`
- **Endpoint:** `/fitness/weights/{id}`
- **Success:** `204 No Content`. **Errors:** `400` invalid id, `404` not found.

## Log workout

- **Method:** `POST`
- **Endpoint:** `/fitness/workouts`
- **Body:** `{ "done_on": "2026-12-02", "routine": "A", "comment": "" }`. `done_on` defaults
  to today. The session takes the currently linked task; nothing else is done to the task.
- **Success:** `201 Created` with the workout.
- **Errors:** `400` — `routine must be A, B or C`, `comment too long`,
  `done_on must be YYYY-MM-DD`, `done_on cannot be in the future`.

## Delete workout

- **Method:** `DELETE`
- **Endpoint:** `/fitness/workouts/{id}`
- **Success:** `204 No Content`. **Errors:** `400` invalid id, `404` not found.

## Settings

- `GET /fitness/settings` → `200 { "task": LinkedTask | null }`
- `PUT /fitness/settings` with `{ "task_id": 12 }` links a task, `{ "task_id": null }` unlinks.
  Answers like `GET`. `400 task not found` for an unknown task. Sessions already logged keep
  the task they were logged with.
