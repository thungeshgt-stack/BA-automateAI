"""Email Assistant tests: rule-based analysis, manual drafts, AI generation (faked LLM)."""

from __future__ import annotations

import pytest

from backend.services.ai_service import AIServiceError
from tests.helpers import create_draft, text_response

QUOTE_EMAIL = (
    "Subject: Website quotation\n\n"
    "Dear team,\n\nWe are planning to redesign our company website and would like a quotation "
    "for design, development and SEO. Could you share your pricing and timeline? We need this "
    "urgently and would like to start by Friday.\n\nRegards,\nPriya Nair"
)


# ---------------------------------------------------------------------------
# Rule-based analysis (no AI key required)
# ---------------------------------------------------------------------------


def test_analyze_detects_quotation_request_with_high_urgency(client):
    response = client.post("/api/emails/analyze", json={"email_text": QUOTE_EMAIL})
    assert response.status_code == 200
    analysis = response.get_json()["data"]["analysis"]
    assert analysis["method"] == "rule_based"
    assert analysis["intent"] == "quotation_request"
    assert analysis["intent_label"] == "Quotation / pricing request"
    assert analysis["urgency"] == "High"
    assert "urgent" in analysis["urgency_reason"].lower()
    assert analysis["suggested_action"]
    assert analysis["summary"]


@pytest.mark.parametrize(
    "email_text, intent, urgency",
    [
        ("I am very disappointed with the delayed delivery. This is unacceptable and I want a refund.", "complaint", "Medium"),
        ("This is not urgent at all, but I am unhappy with the damaged product.", "complaint", "Low"),
        ("Could we schedule a call next week to discuss the partnership?", "meeting_request", "Low"),
        ("Our invoice INV-204 is overdue. Please share the payment status as soon as possible.", "invoice_payment", "High"),
        ("The app is not working since the update. I cannot log in and see an error.", "support_request", "Low"),
        ("Just following up on my previous email. Any update?", "follow_up", "Low"),
        ("No rush, but please send me the brochure when you get a chance.", "information_request", "Low"),
        ("I would like to place an order for 50 units. Please confirm availability this week.", "order_request", "Medium"),
        ("Hello, I wanted to talk to someone about your services.", "general_inquiry", "Low"),
    ],
)
def test_analyze_intents_and_urgency(client, email_text, intent, urgency):
    response = client.post("/api/emails/analyze", json={"email_text": email_text})
    assert response.status_code == 200
    analysis = response.get_json()["data"]["analysis"]
    assert analysis["intent"] == intent
    assert analysis["urgency"] == urgency


def test_analyze_validation(client):
    assert client.post("/api/emails/analyze", json={}).status_code == 400
    assert client.post("/api/emails/analyze", json={"email_text": "   "}).status_code == 400
    assert client.post("/api/emails/analyze", json={"email_text": "Hi", "subject": "x" * 301}).status_code == 400
    unknown = client.post("/api/emails/analyze", json={"email_text": "Hi", "model": "gpt"})
    assert unknown.status_code == 400
    assert unknown.get_json()["error"]["field"] == "model"


# ---------------------------------------------------------------------------
# Manual drafts
# ---------------------------------------------------------------------------


def test_manual_draft_crud(client):
    draft = create_draft(client)
    assert draft["id"] > 0
    assert draft["source"] == "manual"
    assert draft["subject"] == "Re: Website quotation"

    listing = client.get("/api/emails").get_json()["data"]
    assert listing["count"] == 1
    assert listing["drafts"][0]["id"] == draft["id"]
    assert listing["tones"][0] == "Professional"

    # Edit the draft (the UI's "Save changes" button)
    edited_body = "Dear Priya,\n\nThank you for your enquiry. Our team will send the quotation today.\n\nRegards,\nRahul"
    response = client.patch(f"/api/emails/{draft['id']}", json={"body": edited_body, "subject": "Re: Website quotation (updated)"})
    assert response.status_code == 200
    updated = response.get_json()["data"]["draft"]
    assert updated["body"] == edited_body
    assert updated["subject"] == "Re: Website quotation (updated)"

    # Drafts are searchable
    assert client.get("/api/emails?search=quotation").get_json()["data"]["count"] == 1
    assert client.get("/api/emails?search=zzz").get_json()["data"]["count"] == 0

    # Delete
    assert client.delete(f"/api/emails/{draft['id']}").status_code == 200
    assert client.get(f"/api/emails/{draft['id']}").status_code == 404
    assert client.delete(f"/api/emails/{draft['id']}").status_code == 404


def test_manual_draft_validation(client):
    assert client.post("/api/emails", json={"subject": "No body"}).status_code == 400
    assert client.post("/api/emails", json={"body": "   "}).status_code == 400
    assert client.post("/api/emails", json={"body": "x" * 20001}).status_code == 400
    assert client.post("/api/emails", json={"body": "Hi", "source": "ai"}).status_code == 201  # valid enum
    assert client.post("/api/emails", json={"body": "Hi", "source": "robot"}).status_code == 400
    assert client.post("/api/emails", json={"body": "Hi", "subject": "s" * 301}).status_code == 400
    assert client.post("/api/emails", json={"body": "Hi", "to": "someone@example.com"}).status_code == 400

    draft_id = client.get("/api/emails").get_json()["data"]["drafts"][0]["id"]
    assert client.patch(f"/api/emails/{draft_id}", json={"body": ""}).status_code == 400
    assert client.patch(f"/api/emails/{draft_id}", json={"source": "ai"}).status_code == 400
    assert client.patch(f"/api/emails/{draft_id}", json={}).status_code == 400
    assert client.patch("/api/emails/9999", json={"body": "x"}).status_code == 404
    assert client.get("/api/emails/9999").status_code == 404


# ---------------------------------------------------------------------------
# AI reply generation
# ---------------------------------------------------------------------------


def test_generate_without_api_key_returns_clear_error_and_logs_failure(client):
    response = client.post("/api/emails/generate", json={"email_text": QUOTE_EMAIL})
    assert response.status_code == 503
    error = response.get_json()["error"]
    assert error["code"] == "ai_not_configured"
    assert "AI_API_KEY" in error["message"]
    assert ".env" in error["message"]
    assert client.get("/api/emails").get_json()["data"]["count"] == 0

    activities = client.get("/api/activities?tool=generate_email_reply").get_json()["data"]["activities"]
    assert len(activities) == 1
    assert activities[0]["status"] == "error"
    assert "AI_API_KEY" in activities[0]["error_message"]


def test_generate_with_ai_saves_draft(ai_client, fake_ai):
    reply_text = (
        "Subject: Re: Website quotation\n\n"
        "Dear Priya,\n\nThank you for reaching out. We would be glad to help with your website redesign.\n"
        "Our team will share a detailed quotation covering design, development and SEO by [date].\n\n"
        "Best regards,\n[Your Name]\n[Your Title], [Company]"
    )
    ai = fake_ai([text_response(reply_text)])

    response = ai_client.post(
        "/api/emails/generate",
        json={
            "email_text": QUOTE_EMAIL,
            "subject": "Website quotation",
            "tone": "Friendly",
            "instructions": "Mention that we offer SEO as well.",
            "sender_name": "Rahul Sharma",
        },
    )
    assert response.status_code == 201, response.get_json()
    data = response.get_json()["data"]
    draft = data["draft"]
    assert draft["id"] > 0
    assert draft["subject"] == "Re: Website quotation"
    assert draft["body"].startswith("Dear Priya,")
    assert "Subject:" not in draft["body"]
    assert draft["tone"] == "Friendly"
    assert draft["source"] == "ai"
    assert draft["original_email"] == QUOTE_EMAIL
    assert draft["analysis"]["intent"] == "quotation_request"
    assert draft["analysis"]["urgency"] == "High"
    assert data["analysis"] == draft["analysis"]

    # The reply draft is stored in the database and returned by the drafts list.
    listing = ai_client.get("/api/emails").get_json()["data"]
    assert listing["count"] == 1
    assert listing["drafts"][0]["id"] == draft["id"]
    assert listing["drafts"][0]["body"] == draft["body"]

    # The prompt sent to the LLM contained the email, tone and instructions.
    prompt = ai.calls[0]["messages"][1]["content"]
    assert "Friendly" in prompt
    assert "Mention that we offer SEO as well." in prompt
    assert "Rahul Sharma" in prompt
    assert "redesign our company website" in prompt

    # The generation is recorded in activity history as a successful tool execution.
    activities = ai_client.get("/api/activities?tool=generate_email_reply").get_json()["data"]["activities"]
    assert len(activities) == 1
    assert activities[0]["status"] == "success"
    assert f"draft #{draft['id']}" in activities[0]["result_summary"]

    # Editing the generated draft persists.
    edited = "Dear Priya,\n\nPlease find our quotation attached.\n\nRegards,\nRahul"
    response = ai_client.patch(f"/api/emails/{draft['id']}", json={"body": edited})
    assert response.status_code == 200
    assert ai_client.get(f"/api/emails/{draft['id']}").get_json()["data"]["draft"]["body"] == edited


def test_generate_parses_reply_without_subject_line_using_fallback(ai_client, fake_ai):
    fake_ai([text_response("Dear Priya,\n\nThanks for your email. We will revert shortly.\n\nRegards,\nTeam")])
    response = ai_client.post(
        "/api/emails/generate", json={"email_text": "Please share pricing.", "subject": "Pricing enquiry"}
    )
    assert response.status_code == 201
    draft = response.get_json()["data"]["draft"]
    assert draft["subject"] == "Re: Pricing enquiry"
    assert draft["body"].startswith("Dear Priya,")
    assert draft["tone"] == "Professional"  # default tone


def test_generate_strips_markdown_fences(ai_client, fake_ai):
    fake_ai([text_response("```\nSubject: Re: Hello\n\nHi there,\nThanks for writing.\n```")])
    response = ai_client.post("/api/emails/generate", json={"email_text": "Hello, can you help me?"})
    assert response.status_code == 201
    draft = response.get_json()["data"]["draft"]
    assert draft["subject"] == "Re: Hello"
    assert draft["body"] == "Hi there,\nThanks for writing."
    assert "```" not in draft["body"]


def test_generate_provider_error_returns_structured_error_and_logs(ai_client, fake_ai):
    fake_ai([AIServiceError("ai_auth_error", "The AI provider (DeepSeek) rejected the API key (HTTP 401).", 502)])
    response = ai_client.post("/api/emails/generate", json={"email_text": QUOTE_EMAIL})
    assert response.status_code == 502
    error = response.get_json()["error"]
    assert error["code"] == "ai_auth_error"
    assert "rejected the API key" in error["message"]
    assert ai_client.get("/api/emails").get_json()["data"]["count"] == 0
    activities = ai_client.get("/api/activities?tool=generate_email_reply").get_json()["data"]["activities"]
    assert activities[0]["status"] == "error"
    assert "rejected the API key" in activities[0]["error_message"]


def test_generate_empty_reply_is_an_error(ai_client, fake_ai):
    fake_ai([text_response("   ")])
    response = ai_client.post("/api/emails/generate", json={"email_text": QUOTE_EMAIL})
    assert response.status_code == 502
    assert response.get_json()["error"]["code"] == "ai_bad_response"
    assert ai_client.get("/api/emails").get_json()["data"]["count"] == 0


def test_generate_validation(ai_client, fake_ai):
    fake_ai([])  # nothing should reach the LLM
    assert ai_client.post("/api/emails/generate", json={}).status_code == 400
    assert ai_client.post("/api/emails/generate", json={"email_text": "Hi", "tone": "Sarcastic"}).status_code == 400
    assert ai_client.post("/api/emails/generate", json={"email_text": "Hi", "instructions": "i" * 1001}).status_code == 400
    assert ai_client.post("/api/emails/generate", json={"email_text": "Hi", "unknown": 1}).status_code == 400
