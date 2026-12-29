"""Task REST API tests."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.helpers import create_task


def test_create_task_and_appears_in_module(client):
    task = create_task(client, title="Follow up with Rahul", description="Discuss website scope", priority="High")
    assert task["id"] > 0
    assert task["title"] == "Follow up with Rahul"
    assert task["description"] == "Discuss website scope"
    assert task["priority"] == "High"
    assert task["status"] == "Pending"
    assert task["due_date"] is None
    assert task["is_overdue"] is False

    listing = client.get("/api/tasks").get_json()["data"]
    assert listing["count"] == 1
    assert listing["tasks"][0]["id"] == task["id"]
    assert listing["statuses"] == ["Pending", "In Progress", "Completed"]
    assert listing["priorities"] == ["Low", "Medium", "High"]


def test_create_task_defaults(client):
    response = client.post("/api/tasks", json={"title": "Call the supplier"})
    assert response.status_code == 201
    task = response.get_json()["data"]["task"]
    assert task["priority"] == "Medium"
    assert task["status"] == "Pending"
    assert task["due_date"] is None


def test_due_date_formats_and_relative_shortcuts(client):
    today = date.today()
    iso = (today + timedelta(days=3)).isoformat()

    explicit = create_task(client, title="Explicit", due_date=iso)
    assert explicit["due_date"] == iso

    tomorrow = create_task(client, title="Tomorrow", due_date="tomorrow")
    assert tomorrow["due_date"] == (today + timedelta(days=1)).isoformat()

    today_task = create_task(client, title="Today", due_date="TODAY")
    assert today_task["due_date"] == today.isoformat()

    with_time = create_task(client, title="With time", due_date=f"{iso}T10:30:00Z")
    assert with_time["due_date"] == iso


def test_overdue_flag(client):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    overdue = create_task(client, title="Overdue task", due_date=yesterday)
    assert overdue["is_overdue"] is True

    done = create_task(client, title="Completed late task", due_date=yesterday)
    response = client.patch(f"/api/tasks/{done['id']}", json={"status": "Completed"})
    assert response.get_json()["data"]["task"]["is_overdue"] is False


@pytest.mark.parametrize(
    "payload, field",
    [
        ({}, "title"),
        ({"title": "  "}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"title": 5}, "title"),
        ({"title": "Valid", "priority": "Urgent"}, "priority"),
        ({"title": "Valid", "status": "Done"}, "status"),
        ({"title": "Valid", "due_date": "next week"}, "due_date"),
        ({"title": "Valid", "due_date": "2026-13-45"}, "due_date"),
        ({"title": "Valid", "extra": True}, "extra"),
        ({"title": "Valid", "description": "d" * 4001}, "description"),
    ],
)
def test_create_task_validation_errors(client, payload, field):
    response = client.post("/api/tasks", json=payload)
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert error["code"] == "validation_error"
    assert error["field"] == field
    assert client.get("/api/tasks").get_json()["data"]["count"] == 0


def test_update_task_and_clear_due_date(client):
    task = create_task(client, title="Draft proposal", due_date="2099-01-15")
    task_id = task["id"]

    response = client.patch(f"/api/tasks/{task_id}", json={"status": "In Progress", "priority": "High"})
    assert response.status_code == 200
    updated = response.get_json()["data"]["task"]
    assert updated["status"] == "In Progress"
    assert updated["priority"] == "High"
    assert updated["due_date"] == "2099-01-15"

    response = client.put(
        f"/api/tasks/{task_id}",
        json={"title": "Send proposal", "status": "Completed", "due_date": None, "description": "Sent by email"},
    )
    assert response.status_code == 200
    updated = response.get_json()["data"]["task"]
    assert updated["title"] == "Send proposal"
    assert updated["status"] == "Completed"
    assert updated["due_date"] is None
    assert updated["description"] == "Sent by email"

    assert client.get(f"/api/tasks/{task_id}").get_json()["data"]["task"] == updated


def test_update_task_validation_and_missing(client):
    task_id = create_task(client)["id"]
    assert client.patch(f"/api/tasks/{task_id}", json={}).status_code == 400
    assert client.patch(f"/api/tasks/{task_id}", json={"status": "Nope"}).status_code == 400
    assert client.patch(f"/api/tasks/{task_id}", json={"due_date": "soon-ish"}).status_code == 400
    assert client.patch(f"/api/tasks/{task_id}", json={"title": ""}).status_code == 400
    assert client.patch(f"/api/tasks/{task_id}", json={"owner": "me"}).status_code == 400
    assert client.patch("/api/tasks/424242", json={"status": "Completed"}).status_code == 404
    assert client.get("/api/tasks/424242").status_code == 404
    assert client.delete("/api/tasks/424242").status_code == 404


def test_filter_by_status_and_priority(client):
    pending = create_task(client, title="A pending low", priority="Low", status="Pending")
    progress = create_task(client, title="B in progress high", priority="High", status="In Progress")
    completed = create_task(client, title="C completed high", priority="High", status="Completed")

    def titles(query: str) -> list[str]:
        response = client.get(f"/api/tasks{query}")
        assert response.status_code == 200, response.get_json()
        return [task["title"] for task in response.get_json()["data"]["tasks"]]

    assert titles("?status=Completed") == ["C completed high"]
    assert titles("?priority=High") == ["B in progress high", "C completed high"]
    assert sorted(titles("?status=Pending&priority=Low")) == ["A pending low"]
    assert titles("?status=Completed&priority=Low") == []
    # Open tasks are listed before completed ones.
    assert titles("") == ["A pending low", "B in progress high", "C completed high"]

    assert client.get("/api/tasks?status=Bogus").status_code == 400
    assert client.get("/api/tasks?priority=Urgent").status_code == 400
    assert {pending["id"], progress["id"], completed["id"]} == {t["id"] for t in client.get("/api/tasks").get_json()["data"]["tasks"]}


def test_delete_task(client):
    task_id = create_task(client, title="Temporary task")["id"]
    response = client.delete(f"/api/tasks/{task_id}")
    assert response.status_code == 200
    assert response.get_json()["data"]["deleted"]["title"] == "Temporary task"
    assert client.get(f"/api/tasks/{task_id}").status_code == 404
    assert client.get("/api/tasks").get_json()["data"]["count"] == 0
    assert client.delete(f"/api/tasks/{task_id}").status_code == 404
