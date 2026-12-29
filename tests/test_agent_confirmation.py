"""Destructive actions must never run without explicit confirmation."""

from __future__ import annotations

import json

from tests.helpers import create_lead, create_task, multi_tool_response, text_response, tool_response


def _ask_to_delete(ai_client, fake_ai, tool_call, message: str):
    """Send a chat instruction whose scripted model response requests `tool_call`.

    Returns (response_data, scripted_ai) so tests can inspect what the model saw.
    """
    scripted = fake_ai([tool_call, text_response("This needs your confirmation before I do anything.")])
    response = ai_client.post("/api/chat", json={"message": message})
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"], scripted


def test_delete_lead_requires_confirmation_then_executes_on_confirm(ai_client, fake_ai):
    create_lead(ai_client, name="Rahul Sharma", company="ABC Constructions", status="Qualified")

    data, ai = _ask_to_delete(
        ai_client,
        fake_ai,
        tool_response("delete_lead", {"name": "Rahul"}),
        "Delete Rahul's lead.",
    )

    # --- The model's request was parked, not executed ---
    assert len(data["pending_confirmations"]) == 1
    pending = data["pending_confirmations"][0]
    action_id = pending["id"]
    assert pending["status"] == "pending"
    assert pending["tool_name"] == "delete_lead"
    assert pending["arguments"] == {"name": "Rahul"}
    assert pending["description"] == "Delete lead #1: Rahul Sharma from ABC Constructions (status: Qualified)"

    execution = data["tool_executions"][0]
    assert execution["tool"] == "delete_lead"
    assert execution["status"] == "pending_confirmation"
    assert execution["action_id"] == action_id
    assert "Deleted" not in execution["summary"]

    # The model was told explicitly that nothing was deleted yet.
    tool_result = json.loads([m for m in ai.calls[1]["messages"] if m["role"] == "tool"][-1]["content"])
    assert tool_result["status"] == "confirmation_required"
    assert tool_result["action_id"] == action_id
    assert "NOT executed" in tool_result["message"]

    # The lead is still in the database.
    assert ai_client.get("/api/leads/1").status_code == 200
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 1

    activities = ai_client.get("/api/activities").get_json()["data"]["activities"]
    tool_row = next(a for a in activities if a["kind"] == "tool")
    assert tool_row["status"] == "pending_confirmation"
    assert tool_row["tool_name"] == "delete_lead"

    detail = ai_client.get("/api/conversations/1").get_json()["data"]
    assert [a["status"] for a in detail["pending_actions"]] == ["pending"]
    assert detail["messages"][-1]["meta"]["pending_confirmations"][0]["id"] == action_id
    assert ai_client.get("/api/dashboard").get_json()["data"]["stats"]["activity"]["pending_confirmations"] == 1

    # --- Explicit confirmation executes the real deletion ---
    confirm = ai_client.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True})
    assert confirm.status_code == 200, confirm.get_json()
    result = confirm.get_json()["data"]
    assert result["executed"] is True
    assert result["message"] == "Deleted lead #1 (Rahul Sharma from ABC Constructions)."
    assert result["action"]["status"] == "confirmed"
    assert result["tool_execution"]["status"] == "success"
    assert result["conversation_id"] == 1

    assert ai_client.get("/api/leads/1").status_code == 404
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 0

    # The conversation now records the confirmed deletion as a real assistant message.
    detail = ai_client.get("/api/conversations/1").get_json()["data"]
    assert [a["status"] for a in detail["pending_actions"]] == ["confirmed"]
    last = detail["messages"][-1]
    assert last["role"] == "assistant"
    assert last["content"].startswith("Deleted lead #1 (Rahul Sharma from ABC Constructions).")
    assert last["meta"]["confirmation"]["decision"] == "confirmed"
    assert last["meta"]["tool_executions"][0]["status"] == "success"

    # Activity rows: instruction, pending tool, executed tool.
    activities = ai_client.get("/api/activities").get_json()["data"]["activities"]
    assert sorted((a["kind"], a["status"]) for a in activities) == sorted(
        [("instruction", "success"), ("tool", "pending_confirmation"), ("tool", "success")]
    )
    success_row = next(a for a in activities if a["kind"] == "tool" and a["status"] == "success")
    assert success_row["tool_name"] == "delete_lead"
    assert "Deleted lead #1" in success_row["result_summary"]
    assert success_row["arguments"] == {"name": "Rahul"}

    # Replaying the same confirmation is rejected and changes nothing.
    again = ai_client.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True})
    assert again.status_code == 409
    assert again.get_json()["error"]["code"] == "already_resolved"
    cancelled = ai_client.post("/api/chat/confirm", json={"action_id": action_id, "confirm": False})
    assert cancelled.status_code == 409


def test_cancel_keeps_the_record_and_logs_the_cancellation(ai_client, fake_ai):
    create_lead(ai_client, name="Rahul Sharma")
    data, _ = _ask_to_delete(ai_client, fake_ai, tool_response("delete_lead", {"lead_id": 1}), "Delete lead #1")
    action_id = data["pending_confirmations"][0]["id"]

    response = ai_client.post("/api/chat/confirm", json={"action_id": action_id, "confirm": False})
    assert response.status_code == 200
    result = response.get_json()["data"]
    assert result["executed"] is False
    assert result["action"]["status"] == "cancelled"
    assert result["message"] == (
        "Cancelled: Delete lead #1: Rahul Sharma from ABC Constructions (status: New) was not performed."
    )

    # Nothing was deleted.
    assert ai_client.get("/api/leads/1").status_code == 200

    detail = ai_client.get("/api/conversations/1").get_json()["data"]
    assert [a["status"] for a in detail["pending_actions"]] == ["cancelled"]
    last = detail["messages"][-1]
    assert last["content"].startswith("Cancelled:")
    assert last["meta"]["confirmation"]["decision"] == "cancelled"
    assert last["meta"]["tool_executions"][0]["status"] == "cancelled"

    activities = ai_client.get("/api/activities").get_json()["data"]["activities"]
    assert ("tool", "cancelled") in {(a["kind"], a["status"]) for a in activities}
    cancelled_row = next(a for a in activities if a["kind"] == "tool" and a["status"] == "cancelled")
    assert cancelled_row["tool_name"] == "delete_lead"

    # A cancelled action cannot be confirmed afterwards.
    late = ai_client.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True})
    assert late.status_code == 409
    assert ai_client.get("/api/leads/1").status_code == 200


def test_delete_task_requires_confirmation_then_deletes(ai_client, fake_ai):
    task = create_task(ai_client, title="Call Rahul", priority="High", status="Pending")
    data, _ = _ask_to_delete(
        ai_client, fake_ai, tool_response("delete_task", {"task_id": task["id"]}), "Delete the call Rahul task"
    )

    pending = data["pending_confirmations"][0]
    assert pending["description"] == "Delete task #1: 'Call Rahul' (status: Pending, priority: High)"
    assert ai_client.get(f"/api/tasks/{task['id']}").status_code == 200

    confirm = ai_client.post("/api/chat/confirm", json={"action_id": pending["id"], "confirm": True})
    assert confirm.status_code == 200
    assert confirm.get_json()["data"]["executed"] is True
    assert confirm.get_json()["data"]["message"] == "Deleted task #1 ('Call Rahul')."
    assert ai_client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert ai_client.get("/api/tasks").get_json()["data"]["count"] == 0


def test_destructive_call_without_valid_target_is_rejected_before_confirmation(ai_client, fake_ai):
    lead = create_lead(ai_client, name="Rahul Sharma")

    # delete_lead without lead_id or name → invalid_arguments, no pending action.
    data, _ = _ask_to_delete(ai_client, fake_ai, tool_response("delete_lead", {}), "Delete a lead")
    assert data["pending_confirmations"] == []
    assert data["tool_executions"][0]["status"] == "error"
    assert "lead_id or name" in data["tool_executions"][0]["error"]

    # delete_lead with a name that doesn't exist → not_found, no pending action.
    data, _ = _ask_to_delete(ai_client, fake_ai, tool_response("delete_lead", {"name": "Ghost"}), "Delete Ghost")
    assert data["pending_confirmations"] == []
    assert "No lead matching 'Ghost'" in data["tool_executions"][0]["error"]

    # delete_task with a missing ID → not_found, no pending action.
    data, _ = _ask_to_delete(ai_client, fake_ai, tool_response("delete_task", {"task_id": 999}), "Delete task 999")
    assert data["pending_confirmations"] == []
    assert "Task #999 was not found" in data["tool_executions"][0]["error"]

    assert ai_client.get(f"/api/leads/{lead['id']}").status_code == 200
    detail = ai_client.get("/api/conversations/1").get_json()["data"]
    assert detail["pending_actions"] == []
    assert ai_client.get("/api/dashboard").get_json()["data"]["stats"]["activity"]["pending_confirmations"] == 0


def test_confirm_fails_gracefully_when_record_disappeared_meanwhile(ai_client, fake_ai):
    create_lead(ai_client, name="Rahul Sharma")
    data, _ = _ask_to_delete(ai_client, fake_ai, tool_response("delete_lead", {"lead_id": 1}), "Delete lead #1")
    action_id = data["pending_confirmations"][0]["id"]

    # The user deletes the lead manually from the CRM screen in the meantime.
    assert ai_client.delete("/api/leads/1").status_code == 200

    confirm = ai_client.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True})
    assert confirm.status_code == 409
    error = confirm.get_json()["error"]
    assert error["code"] == "not_found"
    assert "Lead #1 was not found" in error["message"]
    assert error["details"]["action_id"] == action_id
    assert error["details"]["conversation_id"] == 1

    # The pending action is closed and the failure is recorded truthfully.
    detail = ai_client.get("/api/conversations/1").get_json()["data"]
    assert [a["status"] for a in detail["pending_actions"]] == ["cancelled"]
    last = detail["messages"][-1]
    assert last["role"] == "assistant"
    assert last["content"].startswith("I couldn't complete that action: Lead #1 was not found.")
    assert last["meta"]["confirmation"]["decision"] == "failed"
    assert last["meta"]["tool_executions"][0]["status"] == "error"

    activities = ai_client.get("/api/activities?kind=tool&status=error").get_json()["data"]["activities"]
    assert len(activities) == 1
    assert activities[0]["tool_name"] == "delete_lead"
    assert "Lead #1 was not found" in activities[0]["error_message"]
    assert ai_client.get("/api/dashboard").get_json()["data"]["stats"]["activity"]["pending_confirmations"] == 0


def test_multiple_pending_actions_are_resolved_independently(ai_client, fake_ai):
    create_lead(ai_client, name="Rahul Sharma")
    create_task(ai_client, title="Old task")

    fake_ai(
        [
            multi_tool_response([("delete_lead", {"lead_id": 1}), ("delete_task", {"task_id": 1})]),
            text_response("I prepared two deletions. Please confirm each one."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Delete lead 1 and task 1"})
    assert response.status_code == 200
    pending = response.get_json()["data"]["pending_confirmations"]
    assert [p["tool_name"] for p in pending] == ["delete_lead", "delete_task"]
    lead_action, task_action = pending[0]["id"], pending[1]["id"]

    # Confirm only the lead deletion.
    first = ai_client.post("/api/chat/confirm", json={"action_id": lead_action, "confirm": True})
    assert first.status_code == 200
    assert ai_client.get("/api/leads/1").status_code == 404
    assert ai_client.get("/api/tasks/1").status_code == 200  # task still waiting

    # The task deletion is still pending and can be confirmed afterwards.
    detail = ai_client.get("/api/conversations/1").get_json()["data"]
    statuses = {a["id"]: a["status"] for a in detail["pending_actions"]}
    assert statuses == {lead_action: "confirmed", task_action: "pending"}

    second = ai_client.post("/api/chat/confirm", json={"action_id": task_action, "confirm": True})
    assert second.status_code == 200
    assert ai_client.get("/api/tasks/1").status_code == 404


def test_confirm_endpoint_validates_its_input(ai_client, fake_ai):
    fake_ai([])  # no LLM call should happen for any of these
    assert ai_client.post("/api/chat/confirm", json={}).status_code == 400
    assert ai_client.post("/api/chat/confirm", json={"action_id": "abc"}).status_code == 400
    bad_type = ai_client.post("/api/chat/confirm", json={"action_id": "abc", "confirm": "yes"})
    assert bad_type.status_code == 400
    assert bad_type.get_json()["error"]["field"] == "confirm"
    assert ai_client.post("/api/chat/confirm", json={"action_id": 123, "confirm": True}).status_code == 400
    extra = ai_client.post("/api/chat/confirm", json={"action_id": "abc", "confirm": True, "force": True})
    assert extra.status_code == 400

    unknown = ai_client.post("/api/chat/confirm", json={"action_id": "does-not-exist", "confirm": True})
    assert unknown.status_code == 404
    assert unknown.get_json()["error"]["code"] == "not_found"
