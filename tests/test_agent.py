"""AI agent orchestration tests (non-destructive flows) using a scripted fake LLM.

These tests prove that tool calls requested by the model execute the REAL
backend handlers against the REAL (temporary) database.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

from backend.agent.orchestrator import MAX_TOOL_ROUNDS
from backend.agent.tools import TOOL_REGISTRY
from backend.services.ai_service import AIResponse, AIServiceError, ToolCallRequest
from tests.helpers import (
    create_lead,
    create_task,
    multi_tool_response,
    text_response,
    tool_response,
)


def _tool_message(call: dict) -> dict:
    """The tool result message that was sent back to the model in a given LLM call."""
    tool_messages = [m for m in call["messages"] if m["role"] == "tool"]
    assert tool_messages, "expected at least one tool result message"
    return json.loads(tool_messages[-1]["content"])


# ---------------------------------------------------------------------------
# Missing API key
# ---------------------------------------------------------------------------


def test_chat_without_api_key_returns_clear_error_and_records_failed_activity(client):
    response = client.post("/api/chat", json={"message": "Show all new leads"})
    assert response.status_code == 503
    body = response.get_json()
    assert body["ok"] is False
    error = body["error"]
    assert error["code"] == "ai_not_configured"
    assert "AI_API_KEY" in error["message"]
    assert ".env" in error["message"]
    conversation_id = error["details"]["conversation_id"]

    # The instruction is stored and logged as an error — nothing is faked.
    history = client.get(f"/api/conversations/{conversation_id}").get_json()["data"]
    assert [m["role"] for m in history["messages"]] == ["user"]
    assert history["messages"][0]["content"] == "Show all new leads"

    activities = client.get("/api/activities").get_json()["data"]["activities"]
    assert len(activities) == 1
    assert activities[0]["kind"] == "instruction"
    assert activities[0]["status"] == "error"
    assert "AI_API_KEY" in activities[0]["error_message"]
    assert activities[0]["instruction"] == "Show all new leads"

    dashboard = client.get("/api/dashboard").get_json()["data"]
    assert dashboard["stats"]["activity"]["errors"] == 1
    assert dashboard["stats"]["leads"]["total"] == 0


def test_chat_validates_input_before_touching_ai(ai_client, fake_ai):
    fake_ai([])  # any LLM call would fail the test
    assert ai_client.post("/api/chat", json={}).status_code == 400
    assert ai_client.post("/api/chat", json={"message": "   "}).status_code == 400
    assert ai_client.post("/api/chat", json={"message": "x" * 4001}).status_code == 400
    assert ai_client.post("/api/chat", json={"message": "hi", "extra": 1}).status_code == 400
    assert ai_client.post("/api/chat", json={"message": "hi", "conversation_id": "abc"}).status_code == 400
    missing = ai_client.post("/api/chat", json={"message": "hi", "conversation_id": 9999})
    assert missing.status_code == 404
    assert missing.get_json()["error"]["code"] == "not_found"
    assert ai_client.get("/api/activities").get_json()["data"]["count"] == 0


# ---------------------------------------------------------------------------
# Core workflow: instruction -> tool -> database -> answer
# ---------------------------------------------------------------------------


def test_agent_creates_lead_through_real_tool_and_persists_everything(ai_client, fake_ai):
    ai = fake_ai(
        [
            tool_response(
                "create_lead",
                {"name": "Rahul", "company": "ABC Constructions", "requirements": "Needs a website"},
            ),
            text_response("I've added Rahul from ABC Constructions as a new lead (lead #1)."),
        ]
    )
    response = ai_client.post(
        "/api/chat", json={"message": "Add a new customer named Rahul from ABC Constructions who needs a website."}
    )
    assert response.status_code == 200, response.get_json()
    data = response.get_json()["data"]

    # 1. The LLM was given the system prompt and the allowlisted tools.
    assert len(ai.calls) == 2
    first_call = ai.calls[0]
    assert first_call["messages"][0]["role"] == "system"
    assert "Current date:" in first_call["messages"][0]["content"]
    assert {t["function"]["name"] for t in first_call["tools"]} == set(TOOL_REGISTRY)
    assert first_call["messages"][-1] == {
        "role": "user",
        "content": "Add a new customer named Rahul from ABC Constructions who needs a website.",
    }

    # 2. The tool result sent back to the LLM is a real success from the backend.
    tool_result = _tool_message(ai.calls[1])
    assert tool_result["ok"] is True
    assert "Created lead #1" in tool_result["summary"]
    assert tool_result["data"]["lead"]["name"] == "Rahul"

    # 3. The lead really exists in the CRM API / database.
    leads = ai_client.get("/api/leads").get_json()["data"]["leads"]
    assert len(leads) == 1
    assert leads[0]["name"] == "Rahul"
    assert leads[0]["company"] == "ABC Constructions"
    assert leads[0]["requirements"] == "Needs a website"
    assert leads[0]["status"] == "New"

    # 4. Response payload for the UI.
    assert data["conversation_id"] == 1
    assert data["message"]["role"] == "assistant"
    assert data["message"]["content"].startswith("I've added Rahul")
    assert data["pending_confirmations"] == []
    assert len(data["tool_executions"]) == 1
    execution = data["tool_executions"][0]
    assert execution["tool"] == "create_lead"
    assert execution["status"] == "success"
    assert execution["arguments"] == {"name": "Rahul", "company": "ABC Constructions", "requirements": "Needs a website"}
    assert "Created lead #1" in execution["summary"]
    assert execution["error"] is None
    assert isinstance(execution["duration_ms"], int)

    # 5. Conversation history persisted with tool metadata.
    conversation = ai_client.get("/api/conversations/1").get_json()["data"]
    assert [m["role"] for m in conversation["messages"]] == ["user", "assistant"]
    assert conversation["messages"][0]["content"].startswith("Add a new customer named Rahul")
    assert conversation["messages"][1]["meta"]["tool_executions"][0]["tool"] == "create_lead"
    assert conversation["conversation"]["title"].startswith("Add a new customer named Rahul")

    # 6. Activity history has one instruction row and one tool row.
    activities = ai_client.get("/api/activities").get_json()["data"]["activities"]
    assert {(a["kind"], a["status"], a["tool_name"]) for a in activities} == {
        ("instruction", "success", None),
        ("tool", "success", "create_lead"),
    }
    instruction_row = next(a for a in activities if a["kind"] == "instruction")
    assert instruction_row["conversation_id"] == 1
    assert "Rahul from ABC Constructions" in instruction_row["result_summary"]


def test_agent_echoes_provider_tool_metadata_back_on_the_next_round(ai_client, fake_ai):
    """Gemini's thought_signature (`extra_content`) must be re-sent with the assistant tool call."""
    extra = {"google": {"thought_signature": "sig-round-trip"}}
    scripted = fake_ai(
        [
            AIResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="call_sig", name="get_dashboard_stats", arguments="{}", extra_content=extra
                    )
                ],
            ),
            text_response("You currently have no leads or tasks."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "How is the business doing?"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["message"]["content"] == "You currently have no leads or tasks."

    second_round_messages = scripted.calls[1]["messages"]
    assistant_msg = next(m for m in second_round_messages if m["role"] == "assistant")
    assert assistant_msg["tool_calls"] == [
        {
            "id": "call_sig",
            "type": "function",
            "function": {"name": "get_dashboard_stats", "arguments": "{}"},
            "extra_content": extra,
        }
    ]
    tool_msg = next(m for m in second_round_messages if m["role"] == "tool")
    assert tool_msg["tool_call_id"] == "call_sig"
    assert json.loads(tool_msg["content"])["ok"] is True


def test_agent_does_not_add_extra_content_for_plain_tool_calls(ai_client, fake_ai):
    scripted = fake_ai(
        [
            tool_response("get_dashboard_stats", {}),
            text_response("All quiet."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Show stats"})
    assert response.status_code == 200, response.get_json()
    assistant_msg = next(m for m in scripted.calls[1]["messages"] if m["role"] == "assistant")
    assert "extra_content" not in assistant_msg["tool_calls"][0]


def test_agent_lists_new_leads_from_database(ai_client, fake_ai):
    create_lead(ai_client, name="New One", email="one@example.com", status="New")
    create_lead(ai_client, name="New Two", email="two@example.com", status="New")
    create_lead(ai_client, name="Qualified One", email="three@example.com", status="Qualified")

    ai = fake_ai(
        [
            tool_response("list_leads", {"status": "New"}),
            text_response("You have 2 new leads: New One and New Two."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Show all new leads."})
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["tool_executions"][0]["status"] == "success"
    assert data["tool_executions"][0]["arguments"] == {"status": "New"}

    tool_result = _tool_message(ai.calls[1])
    assert tool_result["ok"] is True
    assert tool_result["data"]["count"] == 2
    assert sorted(lead["name"] for lead in tool_result["data"]["leads"]) == ["New One", "New Two"]
    assert "Found 2 lead(s) (status New)" in tool_result["summary"]


def test_agent_updates_lead_status_using_partial_name(ai_client, fake_ai):
    lead = create_lead(ai_client, name="Rahul Sharma", status="New")
    create_lead(ai_client, name="Priya Nair", email="priya@example.com", status="New")

    ai = fake_ai(
        [
            tool_response("update_lead_status", {"name": "rahul", "status": "qualified"}),
            text_response("Rahul Sharma's status is now Qualified."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Update Rahul's status to Qualified."})
    assert response.status_code == 200
    execution = response.get_json()["data"]["tool_executions"][0]
    assert execution["status"] == "success"
    assert "New → Qualified" in execution["summary"]

    stored = ai_client.get(f"/api/leads/{lead['id']}").get_json()["data"]["lead"]
    assert stored["status"] == "Qualified"
    # The other lead was not touched.
    others = [lead for lead in ai_client.get("/api/leads").get_json()["data"]["leads"] if lead["id"] != stored["id"]]
    assert others[0]["status"] == "New"
    assert _tool_message(ai.calls[1])["ok"] is True


def test_agent_updates_lead_details(ai_client, fake_ai):
    lead = create_lead(ai_client, name="Rahul Sharma")
    fake_ai(
        [
            tool_response(
                "update_lead",
                {"name": "Rahul Sharma", "company": "ABC Constructions Pvt Ltd", "requirements": "Website and SEO"},
            ),
            text_response("Updated Rahul Sharma's company and requirements."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Rahul now works at ABC Constructions Pvt Ltd and needs SEO too."})
    assert response.status_code == 200
    execution = response.get_json()["data"]["tool_executions"][0]
    assert execution["status"] == "success"
    assert "company:" in execution["summary"] and "requirements:" in execution["summary"]

    stored = ai_client.get(f"/api/leads/{lead['id']}").get_json()["data"]["lead"]
    assert stored["company"] == "ABC Constructions Pvt Ltd"
    assert stored["requirements"] == "Website and SEO"
    assert stored["name"] == "Rahul Sharma"


def test_agent_reports_ambiguous_and_missing_leads_without_changing_data(ai_client, fake_ai):
    first = create_lead(ai_client, name="Rahul Sharma", email="r1@example.com")
    second = create_lead(ai_client, name="Rahul Verma", email="r2@example.com")

    ai = fake_ai(
        [
            tool_response("update_lead_status", {"name": "Rahul", "status": "Contacted"}),
            text_response("Two leads match 'Rahul'. Which one did you mean?"),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Mark Rahul as Contacted."})
    assert response.status_code == 200
    execution = response.get_json()["data"]["tool_executions"][0]
    assert execution["status"] == "error"
    assert "matches multiple leads" in execution["error"]
    result = _tool_message(ai.calls[1])
    assert result["error"]["code"] == "ambiguous"
    assert "#1 Rahul Sharma" in result["error"]["message"] and "#2 Rahul Verma" in result["error"]["message"]

    # Neither lead was modified.
    assert ai_client.get(f"/api/leads/{first['id']}").get_json()["data"]["lead"]["status"] == "New"
    assert ai_client.get(f"/api/leads/{second['id']}").get_json()["data"]["lead"]["status"] == "New"

    # A name that matches nobody produces a not_found error listing existing leads.
    ai = fake_ai(
        [
            tool_response("update_lead_status", {"name": "Ghost", "status": "Contacted"}),
            text_response("I couldn't find a lead named Ghost."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Mark Ghost as Contacted."})
    assert response.status_code == 200
    result = _tool_message(ai.calls[1])
    assert result["error"]["code"] == "not_found"
    assert "Rahul Sharma (#1)" in result["error"]["message"]


def test_agent_creates_high_priority_task_with_tomorrow_deadline(ai_client, fake_ai):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    ai = fake_ai(
        [
            tool_response(
                "create_task",
                {"title": "Follow up with Rahul", "priority": "High", "due_date": "tomorrow"},
            ),
            text_response("Created a high-priority task to follow up with Rahul, due tomorrow."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Create a high-priority task to follow up with Rahul tomorrow."})
    assert response.status_code == 200
    execution = response.get_json()["data"]["tool_executions"][0]
    assert execution["status"] == "success"
    assert "priority High" in execution["summary"] and f"due {tomorrow}" in execution["summary"]

    tasks = ai_client.get("/api/tasks").get_json()["data"]["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Follow up with Rahul"
    assert tasks[0]["priority"] == "High"
    assert tasks[0]["status"] == "Pending"
    assert tasks[0]["due_date"] == tomorrow
    assert _tool_message(ai.calls[1])["ok"] is True


def test_agent_lists_then_updates_task_by_id(ai_client, fake_ai):
    task = create_task(ai_client, title="Send proposal", status="Pending")

    ai = fake_ai(
        [
            tool_response("list_tasks", {"status": "Pending"}),
            tool_response("update_task", {"task_id": task["id"], "status": "Completed", "priority": "High"}),
            text_response("Marked 'Send proposal' as Completed."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Mark my proposal task as done."})
    assert response.status_code == 200
    executions = response.get_json()["data"]["tool_executions"]
    assert [e["tool"] for e in executions] == ["list_tasks", "update_task"]
    assert all(e["status"] == "success" for e in executions)

    # The model saw the task list (with IDs) before calling update_task.
    list_result = _tool_message(ai.calls[1])
    assert list_result["data"]["tasks"][0]["id"] == task["id"]
    update_result = _tool_message(ai.calls[2])
    assert update_result["data"]["task"]["status"] == "Completed"
    assert "status: Pending → Completed" in update_result["summary"]

    stored = ai_client.get(f"/api/tasks/{task['id']}").get_json()["data"]["task"]
    assert stored["status"] == "Completed"
    assert stored["priority"] == "High"


def test_agent_accepts_numeric_string_ids(ai_client, fake_ai):
    task = create_task(ai_client, title="Call supplier")
    fake_ai(
        [
            tool_response("update_task", {"task_id": str(task["id"]), "status": "In Progress"}),
            text_response("Task is now In Progress."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Start the call supplier task."})
    assert response.status_code == 200
    assert response.get_json()["data"]["tool_executions"][0]["status"] == "success"
    assert ai_client.get(f"/api/tasks/{task['id']}").get_json()["data"]["task"]["status"] == "In Progress"


def test_agent_runs_multiple_tool_calls_in_one_turn(ai_client, fake_ai):
    ai = fake_ai(
        [
            multi_tool_response(
                [
                    ("create_lead", {"name": "Rahul", "company": "ABC Constructions"}),
                    ("create_task", {"title": "Send website proposal to Rahul", "priority": "High", "due_date": "tomorrow"}),
                ]
            ),
            text_response("Added the lead and created the follow-up task."),
        ]
    )
    response = ai_client.post(
        "/api/chat", json={"message": "Add Rahul from ABC Constructions and remind me to send him a proposal tomorrow."}
    )
    assert response.status_code == 200
    executions = response.get_json()["data"]["tool_executions"]
    assert [(e["tool"], e["status"]) for e in executions] == [
        ("create_lead", "success"),
        ("create_task", "success"),
    ]
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 1
    assert ai_client.get("/api/tasks").get_json()["data"]["count"] == 1

    # Both tool results were returned to the model in the right order, after the
    # assistant message that requested them.
    second_call = ai.calls[1]
    assistant_with_calls = [m for m in second_call["messages"] if m["role"] == "assistant"][-1]
    assert [tc["function"]["name"] for tc in assistant_with_calls["tool_calls"]] == ["create_lead", "create_task"]
    tool_messages = [json.loads(m["content"]) for m in second_call["messages"] if m["role"] == "tool"]
    assert [result["ok"] for result in tool_messages] == [True, True]
    assert "Created lead #1" in tool_messages[0]["summary"]
    assert "Created task #1" in tool_messages[1]["summary"]


# ---------------------------------------------------------------------------
# Invalid / hostile model output
# ---------------------------------------------------------------------------


def test_invalid_tool_arguments_are_rejected_before_touching_the_database(ai_client, fake_ai):
    ai = fake_ai(
        [
            tool_response("create_lead", {"name": "Bad Email", "email": "not-an-email"}),
            text_response("I couldn't create the lead because the email address was invalid."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Add Bad Email with email not-an-email"})
    assert response.status_code == 200
    execution = response.get_json()["data"]["tool_executions"][0]
    assert execution["status"] == "error"
    assert "valid email" in execution["error"]
    result = _tool_message(ai.calls[1])
    assert result["ok"] is False
    assert result["error"]["code"] == "validation_error"
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 0

    activity = ai_client.get("/api/activities?kind=tool").get_json()["data"]["activities"][0]
    assert activity["status"] == "error"
    assert activity["tool_name"] == "create_lead"
    assert "valid email" in activity["error_message"]


def test_missing_required_and_unknown_arguments_are_rejected(ai_client, fake_ai):
    ai = fake_ai(
        [
            multi_tool_response(
                [
                    ("create_task", {"priority": "High"}),  # no title
                    ("create_lead", {"name": "Rahul", "shell": "rm -rf /"}),  # unknown argument
                    ("list_tasks", {"status": "Whenever"}),  # bad enum value
                    ("delete_task", {"task_id": "abc"}),  # wrong type
                ]
            ),
            text_response("Sorry, those requests had invalid arguments."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Do several invalid things"})
    assert response.status_code == 200
    executions = response.get_json()["data"]["tool_executions"]
    assert all(e["status"] == "error" for e in executions)
    assert "'title' is required" in executions[0]["error"]
    assert "'shell' is not a recognised argument" in executions[1]["error"]
    assert "status" in executions[2]["error"] and "Pending" in executions[2]["error"]
    assert "'task_id' must be an integer" in executions[3]["error"]
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 0
    assert ai_client.get("/api/tasks").get_json()["data"]["count"] == 0
    # All four rejections were reported back to the model.
    tool_messages = [json.loads(m["content"]) for m in ai.calls[1]["messages"] if m["role"] == "tool"]
    assert len(tool_messages) == 4
    assert all(result["ok"] is False for result in tool_messages)


def test_malformed_json_arguments_are_rejected(ai_client, fake_ai):
    ai = fake_ai(
        [
            tool_response("create_lead", '{"name": "Rahul"', call_id="call_1"),
            tool_response("create_lead", '["not", "an", "object"]', call_id="call_2"),
            text_response("The tool request was malformed, so nothing was created."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Add Rahul"})
    assert response.status_code == 200
    executions = response.get_json()["data"]["tool_executions"]
    assert [e["status"] for e in executions] == ["error", "error"]
    assert all("not valid JSON" in e["error"] or "JSON object" in e["error"] for e in executions)
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 0


def test_unknown_tool_requested_by_model_is_blocked(ai_client, fake_ai):
    ai = fake_ai(
        [
            tool_response("run_shell_command", {"command": "del /Q *.*"}),
            text_response("I can't run shell commands; I can only use the business tools."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Delete all files on my computer"})
    assert response.status_code == 200
    execution = response.get_json()["data"]["tool_executions"][0]
    assert execution["tool"] == "run_shell_command"
    assert execution["status"] == "error"
    assert "is not available" in execution["error"]
    result = _tool_message(ai.calls[1])
    assert result["ok"] is False
    assert result["error"]["code"] == "unknown_tool"
    assert "create_lead" in result["error"]["message"]  # lists the tools that ARE allowed

    activity = ai_client.get("/api/activities?kind=tool").get_json()["data"]["activities"][0]
    assert activity["tool_name"] == "run_shell_command" and activity["status"] == "error"


def test_tool_handlers_cannot_be_invoked_without_valid_confirmation_flags(ai_client, fake_ai):
    # Defense in depth: even a destructive tool call inside the model loop creates
    # a pending action and never deletes anything.
    lead = create_lead(ai_client)
    fake_ai([tool_response("delete_lead", {"lead_id": lead["id"]}), text_response("Please confirm the deletion.")])
    response = ai_client.post("/api/chat", json={"message": "Delete Rahul"})
    assert response.status_code == 200
    assert ai_client.get(f"/api/leads/{lead['id']}").status_code == 200
    assert len(response.get_json()["data"]["pending_confirmations"]) == 1


def test_max_tool_rounds_produces_factual_fallback_summary(ai_client, fake_ai):
    script = [tool_response("list_leads", {"status": "New"}, call_id=f"call_{i}") for i in range(MAX_TOOL_ROUNDS)]
    ai = fake_ai(script)
    response = ai_client.post("/api/chat", json={"message": "Keep listing leads forever"})
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert len(ai.calls) == MAX_TOOL_ROUNDS  # stopped after the limit, no extra LLM call
    assert len(data["tool_executions"]) == MAX_TOOL_ROUNDS
    assert data["message"]["content"].startswith("Here is what was executed:")
    assert data["message"]["content"].count("Found 0 lead(s)") == MAX_TOOL_ROUNDS


# ---------------------------------------------------------------------------
# Email + dashboard tools inside the agent
# ---------------------------------------------------------------------------


def test_agent_generates_email_reply_and_saves_draft(ai_client, fake_ai):
    email_text = "Hello, please send us a quotation for a new website. We need it urgently."
    reply_text = "Subject: Re: Website quotation\n\nDear Customer,\n\nThank you for your enquiry. We will send the quotation by [date].\n\nRegards,\n[Your Name]"
    ai = fake_ai(
        [
            tool_response("generate_email_reply", {"email_text": email_text, "tone": "Professional"}),
            text_response(reply_text),  # consumed by the nested email-generation LLM call
            text_response("I generated and saved draft #1 with the reply below."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": f"Generate a professional reply to this email: {email_text}"})
    assert response.status_code == 200, response.get_json()
    data = response.get_json()["data"]
    execution = data["tool_executions"][0]
    assert execution["tool"] == "generate_email_reply" and execution["status"] == "success"
    assert "draft #1" in execution["summary"]

    # Nested call used the email-reply prompt; outer call received the saved draft.
    email_prompt = ai.calls[1]["messages"][0]["content"]
    assert "business email assistant" in email_prompt
    assert "tools" not in ai.calls[1] or ai.calls[1]["tools"] is None
    tool_result = _tool_message(ai.calls[2])
    assert tool_result["ok"] is True
    assert tool_result["data"]["draft"]["id"] == 1
    assert tool_result["data"]["draft"]["source"] == "ai"

    drafts = ai_client.get("/api/emails").get_json()["data"]["drafts"]
    assert len(drafts) == 1
    assert drafts[0]["subject"] == "Re: Website quotation"
    assert drafts[0]["body"].startswith("Dear Customer,")
    assert drafts[0]["original_email"] == email_text
    assert drafts[0]["analysis"]["urgency"] == "High"

    # The execution summary from the orchestrator also mentions the draft and tone.
    assert "tone: Professional" in execution["summary"]


def test_agent_analyzes_email_with_rule_based_tool(ai_client, fake_ai):
    ai = fake_ai(
        [
            tool_response("analyze_email", {"email_text": "I am unhappy with the damaged product. I want a refund immediately!"}),
            text_response("This is a complaint with high urgency."),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "What is this email about and how urgent is it?"})
    assert response.status_code == 200
    result = _tool_message(ai.calls[1])
    assert result["ok"] is True
    assert result["data"]["analysis"]["intent"] == "complaint"
    assert result["data"]["analysis"]["urgency"] == "High"
    assert result["data"]["analysis"]["method"] == "rule_based"
    assert "rule-based" in result["summary"]


def test_agent_answers_dashboard_questions_from_live_database(ai_client, fake_ai):
    create_lead(ai_client, name="L1", email="l1@example.com", status="New")
    create_lead(ai_client, name="L2", email="l2@example.com", status="Converted")
    create_task(ai_client, title="T1", status="Pending")

    ai = fake_ai([tool_response("get_dashboard_stats", {}), text_response("You have 2 leads and 1 pending task.")])
    response = ai_client.post("/api/chat", json={"message": "How is the business doing?"})
    assert response.status_code == 200
    result = _tool_message(ai.calls[1])
    assert result["ok"] is True
    stats = result["data"]["stats"]
    assert stats["leads"]["total"] == 2
    assert stats["leads"]["new"] == 1
    assert stats["leads"]["converted"] == 1
    assert stats["tasks"]["pending"] == 1
    assert "Leads: 2 total" in result["summary"]


def test_agent_lists_email_drafts(ai_client, fake_ai):
    from tests.helpers import create_draft

    create_draft(ai_client, subject="Re: First")
    create_draft(ai_client, subject="Re: Second", source="ai")
    ai = fake_ai([tool_response("list_email_drafts", {"limit": 5}), text_response("You have 2 drafts.")])
    response = ai_client.post("/api/chat", json={"message": "Show my email drafts"})
    assert response.status_code == 200
    result = _tool_message(ai.calls[1])
    assert result["data"]["count"] == 2
    assert {d["subject"] for d in result["data"]["drafts"]} == {"Re: First", "Re: Second"}


# ---------------------------------------------------------------------------
# Provider failures and history
# ---------------------------------------------------------------------------


def test_provider_error_on_first_call_returns_structured_error_and_logs_it(ai_client, fake_ai):
    fake_ai([AIServiceError("ai_auth_error", "The AI provider (DeepSeek) rejected the API key (HTTP 401).", 502)])
    response = ai_client.post("/api/chat", json={"message": "Show all leads"})
    assert response.status_code == 502
    error = response.get_json()["error"]
    assert error["code"] == "ai_auth_error"
    assert "rejected the API key" in error["message"]
    conversation_id = error["details"]["conversation_id"]

    conversation = ai_client.get(f"/api/conversations/{conversation_id}").get_json()["data"]
    assert [m["role"] for m in conversation["messages"]] == ["user"]  # no fake assistant answer

    activity = ai_client.get("/api/activities?kind=instruction").get_json()["data"]["activities"][0]
    assert activity["status"] == "error"
    assert "rejected the API key" in activity["error_message"]


def test_provider_error_after_a_tool_ran_keeps_the_real_work_and_reports_the_error(ai_client, fake_ai):
    fake_ai(
        [
            tool_response("create_lead", {"name": "Rahul"}),
            AIServiceError("ai_timeout", "The AI provider (DeepSeek) did not respond within 5s. Try again.", 504),
        ]
    )
    response = ai_client.post("/api/chat", json={"message": "Add Rahul as a lead"})
    assert response.status_code == 504
    error = response.get_json()["error"]
    assert error["code"] == "ai_timeout"
    assert error["details"]["tool_executions"][0]["status"] == "success"
    assert "conversation_id" in error["details"]

    # The lead was really created before the provider failed, and history shows it.
    assert ai_client.get("/api/leads").get_json()["data"]["count"] == 1
    tool_activity = ai_client.get("/api/activities?kind=tool").get_json()["data"]["activities"][0]
    assert tool_activity["status"] == "success" and tool_activity["tool_name"] == "create_lead"
    instruction = ai_client.get("/api/activities?kind=instruction").get_json()["data"]["activities"][0]
    assert instruction["status"] == "error"


def test_empty_model_response_is_reported_as_an_error_not_a_success(ai_client, fake_ai):
    fake_ai([text_response("   ")])
    response = ai_client.post("/api/chat", json={"message": "Hello"})
    assert response.status_code == 502
    assert response.get_json()["error"]["code"] == "ai_bad_response"
    instruction = ai_client.get("/api/activities?kind=instruction").get_json()["data"]["activities"][0]
    assert instruction["status"] == "error"
    conversation = ai_client.get("/api/conversations").get_json()["data"]["conversations"][0]
    detail = ai_client.get(f"/api/conversations/{conversation['id']}").get_json()["data"]
    assert [m["role"] for m in detail["messages"]] == ["user"]


def test_empty_text_after_tool_call_uses_factual_fallback_summary(ai_client, fake_ai):
    fake_ai([tool_response("create_lead", {"name": "Rahul"}), text_response("   ")])
    response = ai_client.post("/api/chat", json={"message": "Add Rahul as a lead"})
    assert response.status_code == 200
    content = response.get_json()["data"]["message"]["content"]
    assert content.startswith("Here is what was executed:")
    assert "- Created lead #1 ('Rahul') with status New." in content


def test_conversation_history_is_sent_to_the_model_on_follow_up_turns(ai_client, fake_ai):
    ai = fake_ai([tool_response("create_task", {"title": "Call Rahul", "due_date": "tomorrow"}), text_response("Task created.")])
    first = ai_client.post("/api/chat", json={"message": "Create a task to call Rahul tomorrow."})
    assert first.status_code == 200
    conversation_id = first.get_json()["data"]["conversation_id"]

    ai = fake_ai([tool_response("update_task", {"task_id": 1, "status": "Completed"}), text_response("Marked as completed.")])
    second = ai_client.post(
        "/api/chat", json={"message": "Actually, mark it completed.", "conversation_id": conversation_id}
    )
    assert second.status_code == 200
    assert second.get_json()["data"]["conversation_id"] == conversation_id

    messages = ai.calls[0]["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == "Create a task to call Rahul tomorrow."
    assert messages[2]["content"] == "Task created."
    assert messages[3]["content"] == "Actually, mark it completed."
    # Tool chatter is not replayed; the model uses real data instead.
    assert all("tool_calls" not in m for m in messages)

    detail = ai_client.get(f"/api/conversations/{conversation_id}").get_json()["data"]
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["conversation"]["message_count"] == 4
    assert ai_client.get(f"/api/tasks/1").get_json()["data"]["task"]["status"] == "Completed"


def test_conversation_listing_and_deletion(client):
    from tests.helpers import create_lead as seed_lead

    lead = seed_lead(client, name="Temp Lead")
    # Create a conversation directly through the agent is not possible without a key,
    # so verify the empty-list path and 404s here.
    listing = client.get("/api/conversations").get_json()["data"]
    assert listing == {"conversations": [], "count": 0}
    assert client.get("/api/conversations/1").status_code == 404
    assert client.delete("/api/conversations/1").status_code == 404
    assert client.delete(f"/api/leads/{lead['id']}").status_code == 200


def test_deleting_a_conversation_keeps_activity_history(ai_client, fake_ai):
    fake_ai([tool_response("create_task", {"title": "Call Rahul"}), text_response("Task created.")])
    chat = ai_client.post("/api/chat", json={"message": "Create a task to call Rahul"})
    conversation_id = chat.get_json()["data"]["conversation_id"]

    listing = ai_client.get("/api/conversations").get_json()["data"]
    assert listing["count"] == 1
    assert listing["conversations"][0]["message_count"] == 2
    assert listing["conversations"][0]["title"] == "Create a task to call Rahul"

    response = ai_client.delete(f"/api/conversations/{conversation_id}")
    assert response.status_code == 200
    assert ai_client.get(f"/api/conversations/{conversation_id}").status_code == 404
    assert ai_client.get("/api/conversations").get_json()["data"]["count"] == 0

    # Task and activity history survive; activity rows are just detached.
    assert ai_client.get("/api/tasks").get_json()["data"]["count"] == 1
    activities = ai_client.get("/api/activities").get_json()["data"]["activities"]
    assert len(activities) == 2
    assert all(a["conversation_id"] is None for a in activities)
