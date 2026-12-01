# Plan

The user's day plan: time-boxed blocks linked to a task (`task_id`), a calendar event (`event_ref`, see [calendar.md](calendar.md)), both, or neither (free-time, `label` only). The plan never writes to tasks or time entries. Recurring commitments generate blocks on demand.

**Auth:** full-private. All endpoints require a `full` token (see [auth.md](auth.md)).

**Data model:** see [data_models/plan.md](../data_models/plan.md). Business rules and validations: see [business_logic/plan.md](../business_logic/plan.md).

### Plan Block fields

| Field              | Type             | Notes                                                                                |
|--------------------|------------------|--------------------------------------------------------------------------------------|
| `id`               | integer          | Server-assigned.                                                                     |
| `plan_date`        | string           | RFC3339 date-time. The start day only — see note below for multi-day blocks.        |
| `started_at`       | string           | RFC3339 timestamp.                                                                   |
| `ended_at`         | string           | RFC3339 timestamp. Must be strictly after `started_at`. May fall on a different calendar day than `started_at` (multi-day block). |
| `task_id`          | integer \| null  | When set, the block is linked to a task.                                             |
| `task_name`        | string \| null   | Joined from `tasks.name`. `null` for free-time blocks (or if the task was deleted).  |
| `label`            | string           | Always set, 1–200 chars. Auto-filled with task name on Create when omitted.          |
| `note`             | string \| null   | Optional free-form note.                                                             |
| `event_ref`        | string \| null   | Calendar event id this block is linked to, if any. See [business_logic/plan.md](../business_logic/plan.md). |
| `event_name`       | string \| null   | Joined from the linked event's name. `null` when unlinked. Read-only.               |
| `commitment_id`    | integer \| null  | Set when this block was generated from a recurring commitment.                       |
| `task_type`        | string \| null   | Joined from `tasks.task_type` (`standard` / `continuous` / `recurring`). Read-only.  |
| `task_recurrence`  | integer \| null  | Joined from `tasks.recurrence`. Days between recurrences.                            |
| `task_started_at`  | string \| null   | Joined from `tasks.started_at`. RFC3339 timestamp.                                   |
| `task_finished_at` | string \| null   | Joined from `tasks.finished_at`. RFC3339 timestamp.                                  |

The read-only `task_*` fields are always present: the joined task state at fetch time, `null` for free-time blocks or unset task columns.

---

## Get Today's Plan

- **Method:** `GET`
- **Endpoint:** `/plan/today`
- **Description:** Returns today's plan blocks (ordered by `started_at`), the totals split by linked vs. free-time, and the same time-budget payload returned by `GET /tasks/time-entries/summary`. "Today" is the server-timezone date.
- **Success Response:**
  - **Code:** `200 OK`
  - **Content:**
    ```json
    {
      "date": "2026-05-10",
      "blocks": [
        {
          "id": 1,
          "started_at": "2026-05-10T09:00:00Z",
          "ended_at": "2026-05-10T10:30:00Z",
          "task_id": 18,
          "task_name": "Fix server logs",
          "label": "Fix server logs",
          "note": null,
          "task_type": "standard",
          "task_recurrence": null,
          "task_started_at": null,
          "task_finished_at": null
        },
        {
          "id": 2,
          "started_at": "2026-05-10T12:30:00Z",
          "ended_at": "2026-05-10T14:00:00Z",
          "task_id": null,
          "task_name": null,
          "label": "comer",
          "note": null,
          "task_type": null,
          "task_recurrence": null,
          "task_started_at": null,
          "task_finished_at": null
        }
      ],
      "totals": {
        "task_seconds": 5400,
        "free_seconds": 5400
      },
      "budget": {
        "today": 0,
        "week": 32400,
        "daily_target_seconds": 42666,
        "weekly_target_seconds": 288000,
        "pace": {
          "uniform_per_day_seconds": 41492,
          "uniform_today_share_seconds": 39056,
          "weighted_weekday_seconds": 45333,
          "weighted_weekend_seconds": 32000,
          "weighted_today_share_seconds": 42666,
          "remaining_full_days": 6,
          "goal_reached": false
        }
      }
    }
    ```
  - **Fields:**
    - `date`: today's local date (`YYYY-MM-DD`).
    - `blocks`: today's blocks, ordered ascending by `started_at`. Empty array if none.
    - `totals.task_seconds`: sum of durations of blocks with `task_id != null`.
    - `totals.free_seconds`: sum of durations of blocks with `task_id == null`.
    - `budget`: identical shape to `GET /tasks/time-entries/summary` — see [tasks/time-entries.md](tasks/time-entries.md#get-time-entry-summary).
- **Error Responses:**
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to get today's plan`

## Create Plan Block

- **Method:** `POST`
- **Endpoint:** `/plan/blocks`
- **Description:** Creates a plan block. The `plan_date` is derived from `started_at` (UTC date). Either `task_id` or `label` must be provided; when only `task_id` is given, the server auto-fills `label` with the task's current name.
- **Request Body:**
  ```json
  {
    "started_at": "2026-05-10T11:00:00Z",
    "ended_at": "2026-05-10T12:30:00Z",
    "task_id": 7,
    "label": "Sprint planning",
    "note": "Focus on the API v2 PRs",
    "event_ref": "12"
  }
  ```
  - `started_at` (required): RFC3339 timestamp. May span multiple days with `ended_at` (a multi-day block).
  - `ended_at` (required): RFC3339 timestamp, strictly after `started_at`.
  - `task_id` (optional): integer task id. The task must exist.
  - `label` (optional): 1–200 chars after trim. Required if `task_id` is omitted. When `task_id` is set and `label` is omitted, the server fills it with the task name.
  - `note` (optional): free-form string.
  - `event_ref` (optional): a calendar event's id, to link this block to that event (see [business_logic/plan.md](../business_logic/plan.md)). At most one block may link to a given event.
- **Success Response:**
  - **Code:** `201 Created`
  - **Content:** A `PlanBlock` (same shape as `blocks[]` items in `GET /plan/today`).
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `Invalid Body`, `ended_at must be after started_at`, `label or task_id is required`, `label must be at most 200 characters`, `plan block overlaps with an existing one`, `event is already linked to another plan block`, or `task not found` (when `task_id` references a row that does not exist).
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to create plan block`

## Update Plan Block

- **Method:** `PUT`
- **Endpoint:** `/plan/blocks/{id}`
- **Description:** Partially updates a plan block. Only fields present in the body are modified. Two explicit clear-flags exist for nullable fields.
- **Request Body:**
  ```json
  {
    "started_at": "2026-05-10T11:00:00Z",
    "ended_at": "2026-05-10T13:00:00Z",
    "task_id": 7,
    "clear_task": false,
    "label": "Sprint planning extended",
    "note": null,
    "clear_note": true,
    "event_ref": "12",
    "clear_event_ref": false
  }
  ```
  - `started_at` (optional), `ended_at` (optional): RFC3339 timestamps. If only one is provided, it is validated against the persisted other side. Either change triggers an overlap recheck (excluding the row being updated).
  - `task_id` (optional): set to a new task id to relink. Cannot be combined with `clear_task: true`.
  - `clear_task` (optional, boolean): set to `true` to convert a linked block into a free-time block. Mutually exclusive with `task_id`.
  - `label` (optional): new label. Trimmed; must be 1–200 chars after trim.
  - `note` (optional), `clear_note` (optional, boolean): set or clear the note. Use `clear_note: true` to set to `null`.
  - `event_ref` (optional), `clear_event_ref` (optional, boolean): link the block to a calendar event, or unlink it. `clear_event_ref` wins over `event_ref`. Linking does not move the block; it follows the event from the event's next time change.
- **Success Response:**
  - **Code:** `200 OK`
  - **Content:** The updated `PlanBlock`.
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `invalid plan block id`, `Invalid Body`, `ended_at must be after started_at`, `label or task_id is required`, `label must be at most 200 characters`, `plan block overlaps with an existing one`, or `event is already linked to another plan block`.
  - **Code:** `404 Not Found`
    - **Content:** `plan block not found`
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to update plan block`

## Delete Plan Block

- **Method:** `DELETE`
- **Endpoint:** `/plan/blocks/{id}`
- **Description:** Hard delete. A generated block records a skip for its date first, so it is not regenerated.
- **Success Response:**
  - **Code:** `204 No Content`
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `invalid plan block id`
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to delete plan block`

## Get Plan Range

- **Method:** `GET`
- **Endpoint:** `/plan/range`
- **Description:** Plan blocks touching the range (multi-day blocks included), generating any missing blocks from active commitments first.
- **Query Parameters:**
  - `from` (required): `YYYY-MM-DD`.
  - `to` (required): `YYYY-MM-DD`, exclusive, must be after `from`.
- **Success Response:**
  - **Code:** `200 OK`
  - **Content:**
    ```json
    {
      "from": "2026-08-31",
      "to": "2026-09-07",
      "blocks": [
        {
          "id": 2,
          "plan_date": "2026-08-31T00:00:00Z",
          "started_at": "2026-08-31T07:00:00Z",
          "ended_at": "2026-08-31T11:00:00Z",
          "task_id": 4,
          "task_name": "Work",
          "label": "Work",
          "note": null,
          "event_ref": null,
          "commitment_id": 1,
          "task_type": "standard",
          "task_recurrence": null,
          "task_started_at": null,
          "task_finished_at": null
        }
      ]
    }
    ```
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `invalid or missing from`, `invalid or missing to`, or `to must be after from`
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to get plan range`

## List Recurring Commitments

- **Method:** `GET`
- **Endpoint:** `/plan/commitments`
- **Description:** Returns every recurring commitment (active or not).
- **Success Response:**
  - **Code:** `200 OK`
  - **Content:**
    ```json
    [
      {
        "id": 1,
        "task_id": 4,
        "task_name": "Work",
        "label": "Work",
        "days_of_week": [1, 2, 3, 4, 5],
        "start_time": "09:00",
        "end_time": "13:00",
        "active": true
      }
    ]
    ```
  - `days_of_week`: 0 (Sunday) to 6 (Saturday).
- **Error Responses:**
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to list commitments`

## Create Recurring Commitment

- **Method:** `POST`
- **Endpoint:** `/plan/commitments`
- **Description:** Creates a recurring commitment. Does not itself create any plan_blocks — those are materialized the next time a range covering a matching date is read (`GET /plan/range`, or internally by the capacity domain).
- **Request Body:**
  ```json
  {
    "task_id": 4,
    "label": "Work",
    "days_of_week": [1, 2, 3, 4, 5],
    "start_time": "09:00",
    "end_time": "13:00"
  }
  ```
  - `task_id` (required): must reference an existing task.
  - `label` (required): 1–200 chars after trim.
  - `days_of_week` (required): non-empty array, values 0–6.
  - `start_time` / `end_time` (required): `HH:MM`, `end_time` after `start_time`.
- **Success Response:**
  - **Code:** `201 Created`
  - **Content:** A commitment (same shape as `GET /plan/commitments` items), with `active: true`.
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `Invalid Body`, `label or task_id is required`, `label must be at most 200 characters`, `days_of_week must not be empty`, or `task not found` (unknown `task_id`)
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to create commitment`

## Update Recurring Commitment

- **Method:** `PUT`
- **Endpoint:** `/plan/commitments/{id}`
- **Description:** Partially updates a commitment. Only fields present in the body are modified.
- **Request Body:**
  ```json
  {
    "label": "Work (mornings)",
    "days_of_week": [1, 2, 3, 4, 5],
    "start_time": "08:00",
    "end_time": "12:00",
    "active": false
  }
  ```
  - All fields optional; same validation as Create. Changing days or times moves the generated blocks from today on; `active: false` removes the unstarted ones.
  - `task_id` cannot be changed — there is no field for it. Delete and recreate the commitment to point it at a different task.
- **Success Response:**
  - **Code:** `200 OK`
  - **Content:** The updated commitment.
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `invalid commitment id`, `Invalid Body`, `label or task_id is required` (returned for an empty label — the message is shared with plan-block validation and is misleading here since `task_id` isn't part of this request), `label must be at most 200 characters`, or `days_of_week must not be empty`
  - **Code:** `404 Not Found`
    - **Content:** `commitment not found`
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to update commitment`

## Delete Recurring Commitment

- **Method:** `DELETE`
- **Endpoint:** `/plan/commitments/{id}`
- **Description:** Deletes the commitment and its unstarted blocks. Past blocks stay as ordinary blocks.
- **Success Response:**
  - **Code:** `204 No Content`
- **Error Responses:**
  - **Code:** `400 Bad Request`
    - **Content:** `invalid commitment id`
  - **Code:** `500 Internal Server Error`
    - **Content:** `Failed to delete commitment`
