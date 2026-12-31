# Fitness

Weight loss tracking: a weight log, a log of workout sessions (routines A, B and C), the task
sessions are linked to, the [habits](habits.md) that follow sessions and weigh-ins, the
exercises of each routine with the weight lifted on each, and the stats the web page shows. A
routine's exercises live here (migration `0005_exercises` seeds the gym plan); the rest of its
content (session structure, cardio, stretches) is static in gv-web.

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

### Exercise

| Field      | Type           | Notes                                                        |
|------------|----------------|--------------------------------------------------------------|
| `id`       | integer        | Server-assigned.                                             |
| `routine`  | string         | `A`, `B` or `C`.                                             |
| `position` | integer        | Order within the routine; a new exercise goes last.          |
| `name`     | string         | Required, up to 100 chars.                                   |
| `reps`     | string         | Free text (`"3 × 12"`, `"3 × 20-30 s"`), up to 50 chars.     |
| `notes`    | string         | Technique cue, up to 300 chars.                              |
| `last_kg`  | string \| null | Overview only: the latest lift.                              |
| `best_kg`  | string \| null | Overview only: the heaviest lift.                            |
| `lifts`    | Lift[]         | Overview only, oldest first.                                 |

### Lift

| Field         | Type    | Notes                                                |
|---------------|---------|------------------------------------------------------|
| `id`          | integer | Server-assigned.                                     |
| `exercise_id` | integer | Deleting the exercise deletes its lifts.             |
| `lifted_on`   | string  | `YYYY-MM-DD`. One per exercise and day.              |
| `weight_kg`   | string  | `NUMERIC(6,2)`, 0 or more and under 1000.            |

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
    "workout_habit": { "id": 2, "name": "Gym" },
    "weight_habit": { "id": 1, "name": "Weight" },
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
    "log": [{ "id": 27, "done_on": "2026-12-01", "routine": "A", "task_id": 12, "comment": "" }],
    "exercises": [{
      "id": 1, "routine": "A", "position": 1, "name": "Prensa de piernas", "reps": "3 × 12",
      "notes": "…", "last_kg": "80.00", "best_kg": "80.00",
      "lifts": [{ "id": 3, "exercise_id": 1, "lifted_on": "2026-12-01", "weight_kg": "80.00" }]
    }]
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
  - `task`, `workout_habit` and `weight_habit` are `null` when none is linked.
  - `exercises` ordered by routine, then position.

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

- `GET /fitness/settings` → `200 { "task": LinkedTask | null, "workout_habit": LinkedHabit | null,
  "weight_habit": LinkedHabit | null }`, a linked habit being `{ "id", "name" }`.
- `PUT /fitness/settings` with any of `task_id`, `workout_habit_id` and `weight_habit_id`: an id
  links, `null` unlinks, a field left out keeps its link. Answers like `GET`.
  - Sessions already logged keep the task they were logged with. A linked habit counts every
    session or weigh-in, those from before the link included.
  - Deleting the task or habit clears its link.
- **Errors:** `400` — `task not found`, `habit not found`, `a habit cannot follow both workouts
  and weight`.

## Exercises

- `POST /fitness/exercises` — body `{ "routine": "A", "name": "…", "reps": "3 × 12", "notes": "" }`.
  `201` with the exercise (without `last_kg`, `best_kg`, `lifts`), placed last in its routine.
- `PUT /fitness/exercises/{id}` — body `{ "name", "reps", "notes" }`, all replaced. `200` with
  the exercise; `404` when missing. The routine cannot be changed.
- `DELETE /fitness/exercises/{id}` — `204`, its lifts go with it; `404` when missing.
- **Errors:** `400` — `routine must be A, B or C`, `name is required`, `name too long`,
  `reps too long`, `notes too long`, `invalid exercise id`.

## Lifts

- `POST /fitness/exercises/{id}/lifts` — body `{ "lifted_on": "2026-12-10", "weight_kg": 42.5 }`.
  `lifted_on` defaults to today; a second lift on the same day replaces the first. `201` with
  the lift; `404` when the exercise is missing.
- `DELETE /fitness/lifts/{id}` — `204`; `404` when missing.
- **Errors:** `400` — `weight_kg is required`, `weight_kg must be at least 0 and under 1000`,
  `lifted_on must be YYYY-MM-DD`, `lifted_on cannot be in the future`, `invalid exercise id`,
  `invalid lift id`.
