"""Fitness over HTTP against the running API."""

from tests.e2e.conftest import APIClient, truncate_tables


def test_requires_auth(client: APIClient) -> None:
    assert client.do("GET", "/fitness").status_code == 401


def test_fitness_lifecycle(authed: APIClient) -> None:
    truncate_tables()
    task = authed.do("POST", "/tasks/tasks", {"name": "Exercise", "task_type": "continuous"})
    assert task.status_code == 201
    task_id = task.json()["id"]

    resp = authed.do("PUT", "/fitness/settings", {"task_id": task_id})
    assert resp.status_code == 200
    assert resp.json()["task"]["name"] == "Exercise"

    resp = authed.do("POST", "/fitness/weights", {"measured_on": "2026-11-01", "weight_kg": 78})
    assert resp.status_code == 201
    resp = authed.do("POST", "/fitness/weights", {"measured_on": "2026-11-20", "weight_kg": 76.5})
    weight_id = resp.json()["id"]

    resp = authed.do("POST", "/fitness/workouts", {"done_on": "2026-11-20", "routine": "A"})
    assert resp.status_code == 201
    workout = resp.json()
    assert workout["task_id"] == task_id

    overview = authed.do("GET", "/fitness").json()
    assert overview["task"]["id"] == task_id
    assert overview["weight"]["current_kg"] == "76.50"
    assert overview["weight"]["lost_kg"] == "1.50"
    assert overview["workouts"]["total"] == 1
    assert overview["workouts"]["next_routine"] == "B"
    assert len(overview["weeks"]) == 12

    assert authed.do("DELETE", f"/fitness/workouts/{workout['id']}").status_code == 204
    assert authed.do("DELETE", f"/fitness/weights/{weight_id}").status_code == 204
    assert authed.do("DELETE", f"/fitness/weights/{weight_id}").status_code == 404
    overview = authed.do("GET", "/fitness").json()
    assert overview["workouts"]["total"] == 0
    assert [w["measured_on"] for w in overview["weights"]] == ["2026-11-01"]


def test_validation(authed: APIClient) -> None:
    for path, body, message in [
        ("/fitness/weights", {"weight_kg": 5}, "weight_kg must be between 20 and 400"),
        ("/fitness/workouts", {"routine": "X"}, "routine must be A, B or C"),
        ("/fitness/workouts", {"routine": "A", "done_on": "2999-01-01"}, "cannot be in"),
    ]:
        resp = authed.do("POST", path, body)
        assert resp.status_code == 400
        assert message in resp.json()["error"]
    resp = authed.do("PUT", "/fitness/settings", {"task_id": 999999})
    assert resp.status_code == 400


def test_exercise_lifts(authed: APIClient) -> None:
    truncate_tables()
    resp = authed.do(
        "POST", "/fitness/exercises", {"routine": "A", "name": "Prensa", "reps": "3 x 12"}
    )
    assert resp.status_code == 201
    ex_id = resp.json()["id"]
    for day, kg in [("2026-11-20", 60), ("2026-11-27", 70), ("2026-12-01", 65)]:
        resp = authed.do(
            "POST", f"/fitness/exercises/{ex_id}/lifts", {"lifted_on": day, "weight_kg": kg}
        )
        assert resp.status_code == 201
    lift_id = resp.json()["id"]

    [ex] = authed.do("GET", "/fitness").json()["exercises"]
    assert (ex["name"], ex["reps"], ex["last_kg"], ex["best_kg"]) == (
        "Prensa",
        "3 x 12",
        "65.00",
        "70.00",
    )
    assert [lf["lifted_on"] for lf in ex["lifts"]] == ["2026-11-20", "2026-11-27", "2026-12-01"]

    assert authed.do("DELETE", f"/fitness/lifts/{lift_id}").status_code == 204
    resp = authed.do("PUT", f"/fitness/exercises/{ex_id}", {"name": "Prensa 45°", "reps": "4 x 8"})
    assert resp.status_code == 200
    [ex] = authed.do("GET", "/fitness").json()["exercises"]
    assert (ex["name"], ex["last_kg"]) == ("Prensa 45°", "70.00")

    assert authed.do("DELETE", f"/fitness/exercises/{ex_id}").status_code == 204
    assert authed.do("GET", "/fitness").json()["exercises"] == []
    resp = authed.do("POST", f"/fitness/exercises/{ex_id}/lifts", {"weight_kg": 1})
    assert resp.status_code == 404
