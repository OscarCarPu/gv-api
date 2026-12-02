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
