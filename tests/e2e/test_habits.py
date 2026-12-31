"""Habits over HTTP against the running API."""

from tests.e2e.conftest import APIClient, truncate_tables


def test_requires_auth(client: APIClient) -> None:
    assert client.do("GET", "/habits").status_code == 401


def test_manual_habit_lifecycle(authed: APIClient) -> None:
    truncate_tables()
    resp = authed.do("POST", "/habits", {"name": "Teeth", "target_min": 2})
    assert resp.status_code == 201
    habit_id = resp.json()["id"]

    for day, value in [("2025-01-30", 2), ("2025-01-31", 1), ("2025-01-31", 2)]:
        log = {"habit_id": habit_id, "date": day, "value": value}
        assert authed.do("POST", "/habits/log", log).status_code == 204

    [row] = authed.do("GET", "/habits?date=2025-01-31").json()
    assert (row["log_value"], row["period_value"]) == (2, 2)
    assert (row["current_streak"], row["longest_streak"]) == (0, 2)

    path = f"/habits/{habit_id}/history?frequency=daily&start_at=2025-01-29&end_at=2025-02-01"
    assert authed.do("GET", path).json()["data"] == [
        {"date": "2025-01-30", "value": 2},
        {"date": "2025-01-31", "value": 2},
        {"date": "2025-02-01", "value": 0},
    ]

    assert authed.do("DELETE", f"/habits/{habit_id}").status_code == 204
    assert authed.do("GET", "/habits").json() == []


def test_habits_linked_from_fitness(authed: APIClient) -> None:
    truncate_tables()
    weekly = {"frequency": "weekly", "target_min": 1}
    kg = authed.do("POST", "/habits", {"name": "Weight"} | weekly).json()
    gym = authed.do("POST", "/habits", {"name": "Gym"} | weekly).json()
    authed.do("POST", "/fitness/weights", {"measured_on": "2026-11-18", "weight_kg": 70.5})
    authed.do("POST", "/fitness/workouts", {"done_on": "2026-11-18", "routine": "A"})
    authed.do("POST", "/fitness/workouts", {"done_on": "2026-11-20", "routine": "B"})

    log = {"habit_id": gym["id"], "date": "2026-11-19", "value": 5}
    assert authed.do("POST", "/habits/log", log).status_code == 204

    links = {"workout_habit_id": gym["id"], "weight_habit_id": kg["id"]}
    linked = authed.do("PUT", "/fitness/settings", links)
    assert linked.status_code == 200
    assert linked.json()["workout_habit"] == {"id": gym["id"], "name": "Gym"}
    assert authed.do("GET", "/fitness").json()["weight_habit"] == {"id": kg["id"], "name": "Weight"}

    weight, workouts = authed.do("GET", "/habits?date=2026-11-20").json()
    assert weight["period_value"] == 1
    assert weight["weight"] == {
        "last_kg": "70.50",
        "measured_on": "2026-11-18",
        "goal_kg": "65.00",
    }
    assert (workouts["log_value"], workouts["period_value"]) == (1, 2)

    assert authed.do("POST", "/habits/log", log).status_code == 400

    authed.do("PUT", "/fitness/settings", {"workout_habit_id": None})
    weight, manual = authed.do("GET", "/habits?date=2026-11-20").json()
    assert (weight["source"], manual["source"]) == ("weight", "manual")
    assert (manual["log_value"], manual["period_value"]) == (None, 5)
