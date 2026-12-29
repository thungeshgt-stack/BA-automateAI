"""Dashboard analytics, activity history, health and settings tests."""

from __future__ import annotations

from tests.helpers import create_draft, create_lead, create_task, text_response, tool_response


def test_dashboard_is_empty_and_zeroed_on_a_fresh_database(client):
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    data = response.get_json()["data"]
    stats = data["stats"]
    assert stats["leads"] == {"total": 0, "new": 0, "contacted": 0, "qualified": 0, "converted": 0}
    assert stats["tasks"]["total"] == 0
    assert stats["tasks"]["pending"] == 0
    assert stats["tasks"]["completed"] == 0
    assert stats["email_drafts"]["total"] == 0
    assert stats["documents"]["total"] == 0
    assert stats["activity"]["instructions"] == 0
    assert stats["activity"]["tool_executions"] == 0
    assert data["pipeline"] == [
        {"status": "New", "count": 0, "percent": 0.0},
        {"status": "Contacted", "count": 0, "percent": 0.0},
        {"status": "Qualified", "count": 0, "percent": 0.0},
        {"status": "Converted", "count": 0, "percent": 0.0},
    ]
    assert data["recent_activities"] == []
    assert data["recent_tool_executions"] == []
    assert data["ai"]["configured"] is False


def test_dashboard_statistics_match_database_records(client):
    # --- Seed through the REST API (the same way the UI does) ---
    create_lead(client, name="L1", email="l1@example.com", status="New")
    create_lead(client, name="L2", email="l2@example.com", status="New")
    create_lead(client, name="L3", email="l3@example.com", status="Contacted")
    create_lead(client, name="L4", email="l4@example.com", status="Qualified")
    create_lead(client, name="L5", email="l5@example.com", status="Converted")

    create_task(client, title="T1", status="Pending", priority="High", due_date="tomorrow")
    create_task(client, title="T2", status="Pending", priority="Low", due_date="2020-01-01")
    create_task(client, title="T3", status="In Progress", priority="High")
    create_task(client, title="T4", status="Completed", priority="Medium", due_date="2020-01-02")

    create_draft(client, subject="D1", source="manual")
    create_draft(client, subject="D2", source="ai")

    stats = client.get("/api/dashboard").get_json()["data"]["stats"]
    # Compare against the actual list endpoints (the database truth).
    leads = client.get("/api/leads").get_json()["data"]["leads"]
    tasks = client.get("/api/tasks").get_json()["data"]["tasks"]
    drafts = client.get("/api/emails").get_json()["data"]["drafts"]

    assert stats["leads"]["total"] == len(leads) == 5
    assert stats["leads"]["new"] == sum(1 for lead in leads if lead["status"] == "New") == 2
    assert stats["leads"]["contacted"] == 1
    assert stats["leads"]["qualified"] == 1
    assert stats["leads"]["converted"] == 1
    assert sum(stats["leads"][key] for key in ("new", "contacted", "qualified", "converted")) == stats["leads"]["total"]

    assert stats["tasks"]["total"] == len(tasks) == 4
    assert stats["tasks"]["pending"] == 2
    assert stats["tasks"]["in_progress"] == 1
    assert stats["tasks"]["completed"] == 1
    assert stats["tasks"]["overdue"] == 1  # T2 only: T4 is completed, T1 is due tomorrow
    assert stats["tasks"]["high_priority"] == 2

    assert stats["email_drafts"]["total"] == len(drafts) == 2
    assert stats["email_drafts"]["ai_generated"] == 1
    assert stats["email_drafts"]["manual"] == 1

    data = client.get("/api/dashboard").get_json()["data"]
    assert [p["count"] for p in data["pipeline"]] == [2, 1, 1, 1]
    assert sum(p["percent"] for p in data["pipeline"]) == 100.0
    assert data["pipeline"][0]["percent"] == 40.0
    assert len(data["recent_leads"]) == 5
    # Upcoming = everything not completed, earliest deadline first, undated last.
    assert [t["title"] for t in data["upcoming_tasks"]] == ["T2", "T1", "T3"]
    assert data["task_priorities"] == [
        {"priority": "Low", "count": 1},
        {"priority": "Medium", "count": 1},
        {"priority": "High", "count": 2},
    ]

    # Mutations are reflected immediately (no caching, no hardcoded numbers).
    new_lead = next(lead for lead in leads if lead["status"] == "New")
    client.patch(f"/api/leads/{new_lead['id']}", json={"status": "Converted"})
    after = client.get("/api/dashboard").get_json()["data"]["stats"]["leads"]
    assert after["total"] == 5
    assert after["converted"] == 2
    assert after["new"] == 1

    client.delete(f"/api/tasks/{tasks[0]['id']}")
    after_tasks = client.get("/api/dashboard").get_json()["data"]["stats"]["tasks"]
    assert after_tasks["total"] == 3


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["ai"] is False
    assert data["version"] == "0.1.0"


def test_settings_exposes_ai_status_without_secrets(ai_client):
    response = ai_client.get("/api/settings")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["ai"]["configured"] is True
    assert data["ai"]["provider"] == "deepseek"
    assert data["ai"]["model"] == "deepseek-chat"
    assert data["ai"]["has_api_key"] is True
    assert "api_key" not in data["ai"]
    assert "test-key-not-a-real-credential" not in response.get_data(as_text=True)

    assert data["safety"]["confirmation_required"] is True
    assert data["safety"]["arbitrary_code_execution"] is False
    assert data["safety"]["destructive_tools"] == ["delete_lead", "delete_task"]
    assert "create_lead" in data["safety"]["tools"]
    assert data["database"]["persistent"] is True


def test_ai_test_endpoint_without_key(client):
    response = client.post("/api/ai/test")
    assert response.status_code == 503
    error = response.get_json()["error"]
    assert error["code"] == "ai_not_configured"
    assert "AI_API_KEY" in error["message"]


def test_ai_test_endpoint_with_fake_provider(ai_client, fake_ai):
    fake_ai([text_response("OK")])
    response = ai_client.post("/api/ai/test")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["reply"] == "OK"
    assert data["provider"] == "deepseek"
    assert data["model"] == "deepseek-chat"
    assert isinstance(data["latency_ms"], int)


def test_activity_history_records_instruction_tool_and_errors(ai_client, fake_ai):
    # Turn 1: successful tool call + final answer.
    fake_ai(
        [
            tool_response("create_lead", {"name": "Rahul", "company": "ABC Constructions"}),
            text_response("Created lead #1 for Rahul from ABC Constructions."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Add a customer named Rahul from ABC Constructions"})
    assert response.status_code == 200
    conversation_id = response.get_json()["data"]["conversation_id"]

    # Turn 2: tool error (lead does not exist) — still recorded.
    fake_ai(
        [
            tool_response("update_lead_status", {"name": "Nobody", "status": "Qualified"}),
            text_response("I could not find a lead named Nobody."),
        ]
    )
    response = ai_client.post(
        "/api/chat", json={"message": "Mark Nobody as Qualified", "conversation_id": conversation_id}
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["tool_executions"][0]["status"] == "error"

    listing = ai_client.get("/api/activities").get_json()["data"]
    activities = listing["activities"]
    assert listing["count"] == 4  # 2 instruction rows + 2 tool-execution rows
    instructions = [a for a in activities if a["kind"] == "instruction"]
    tools = [a for a in activities if a["kind"] == "tool"]
    assert len(instructions) == 2
    assert len(tools) == 2

    assert all(a["conversation_id"] == conversation_id for a in activities)
    assert all(a["created_at"].endswith("Z") for a in activities)
    assert all(a["status"] == "success" for a in instructions)
    assert {a["instruction"] for a in instructions} == {
        "Add a customer named Rahul from ABC Constructions",
        "Mark Nobody as Qualified",
    }
    assert all(a["duration_ms"] is not None for a in activities)

    create = next(t for t in tools if t["tool_name"] == "create_lead")
    assert create["status"] == "success"
    assert create["arguments"] == {"name": "Rahul", "company": "ABC Constructions"}
    assert "Created lead #1" in create["result_summary"]

    failed = next(t for t in tools if t["tool_name"] == "update_lead_status")
    assert failed["status"] == "error"
    assert failed["arguments"] == {"name": "Nobody", "status": "Qualified"}
    assert failed["error_message"] and "Nobody" in failed["error_message"]

    # Filters
    only_tools = ai_client.get("/api/activities?kind=tool").get_json()["data"]
    assert only_tools["count"] == 2 and all(a["kind"] == "tool" for a in only_tools["activities"])

    only_errors = ai_client.get("/api/activities?status=error").get_json()["data"]
    assert only_errors["count"] == 1
    assert only_errors["activities"][0]["tool_name"] == "update_lead_status"

    by_tool = ai_client.get("/api/activities?tool=create_lead").get_json()["data"]
    assert by_tool["count"] == 1

    limited = ai_client.get("/api/activities?limit=2").get_json()["data"]
    assert limited["count"] == 2

    for bad in ("?limit=abc", "?limit=0x", "?kind=bogus", "?status=weird"):
        assert ai_client.get(f"/api/activities{bad}").status_code == 400


def test_dashboard_shows_recent_ai_activity_and_tool_executions(ai_client, fake_ai):
    fake_ai([tool_response("create_lead", {"name": "Rahul"}), text_response("Done: created lead #1 (Rahul).")])
    ai_client.post("/api/chat", json={"message": "Add Rahul as a lead"})

    data = ai_client.get("/api/dashboard").get_json()["data"]
    stats = data["stats"]
    assert stats["leads"]["total"] == 1
    assert stats["leads"]["new"] == 1
    assert stats["activity"]["instructions"] == 1
    assert stats["activity"]["tool_executions"] == 1
    assert stats["activity"]["errors"] == 0

    assert len(data["recent_activities"]) == 1
    assert data["recent_activities"][0]["instruction"] == "Add Rahul as a lead"
    assert data["recent_activities"][0]["status"] == "success"
    assert len(data["recent_tool_executions"]) == 1
    assert data["recent_tool_executions"][0]["tool_name"] == "create_lead"
    assert data["recent_tool_executions"][0]["status"] == "success"
    assert data["recent_leads"][0]["name"] == "Rahul"
