"""LLM-powered email reply generation (requires a configured AI provider)."""

from __future__ import annotations

import re

from .ai_service import AIService, AIServiceError

EMAIL_TONES = ("Professional", "Friendly", "Formal", "Concise", "Firm", "Apologetic")

_SYSTEM_PROMPT = """You are a professional business email assistant. You write ready-to-send replies to incoming emails.

Output format (strict):
- The first line must be exactly: Subject: <reply subject>
- Then one blank line.
- Then the complete email body in plain text (greeting, paragraphs, sign-off). Do NOT include the To/From headers.
- No markdown, no code fences, no commentary before or after the email.

Content rules:
- Address every question or request in the incoming email that can be answered from the email or the user's instructions.
- Never invent prices, dates, commitments, order numbers or policies. If a specific detail is needed but unknown, use a clear square-bracket placeholder such as [price] or [date].
- Match the requested tone.
- If a sender name is provided, sign off with that name; otherwise sign off with [Your Name] followed by [Your Title], [Company].
- Keep it concise and well structured; use short paragraphs and, when helpful, a bulleted list."""


def _fallback_subject(subject: str | None) -> str:
    base = (subject or "").strip()
    if base:
        if base.lower().startswith("re:"):
            return base
        return f"Re: {base}"
    return "Re: Your enquiry"


def build_reply_messages(
    *,
    email_text: str,
    subject: str | None = None,
    tone: str = "Professional",
    instructions: str | None = None,
    sender_name: str | None = None,
    sender_title: str | None = None,
    company: str | None = None,
) -> list[dict]:
    context_lines = [f"Tone: {tone}"]
    if sender_name:
        context_lines.append(f"Sign off as: {sender_name}" + (f", {sender_title}" if sender_title else ""))
    if company:
        context_lines.append(f"Company: {company}")
    if instructions:
        context_lines.append(f"Additional instructions from the user: {instructions}")
    if subject:
        context_lines.append(f"Incoming email subject: {subject}")
    context_lines.append("Incoming email:\n<<<\n" + email_text.strip() + "\n>>>")
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(context_lines)},
    ]


def parse_reply(raw: str, fallback_subject: str) -> tuple[str, str]:
    """Split the model output into (subject, body)."""
    text = (raw or "").strip()
    # Strip an accidental ```...``` fence wrapping the whole answer.
    fence = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    if not text:
        raise AIServiceError("ai_bad_response", "The AI provider returned an empty email reply.", 502)

    subject = fallback_subject
    body = text
    lines = text.splitlines()
    if lines and lines[0].strip().lower().startswith("subject:"):
        parsed = lines[0].split(":", 1)[1].strip()
        if parsed:
            subject = parsed
        body = "\n".join(lines[1:]).lstrip("\n").strip()
    if not body:
        raise AIServiceError("ai_bad_response", "The AI provider returned an email without a body.", 502)
    return subject[:300], body[:20000]


def generate_reply(
    ai: AIService,
    *,
    email_text: str,
    subject: str | None = None,
    tone: str = "Professional",
    instructions: str | None = None,
    sender_name: str | None = None,
    sender_title: str | None = None,
    company: str | None = None,
) -> dict:
    """Generate a reply draft via the LLM. Returns {subject, body, tone, usage}."""
    messages = build_reply_messages(
        email_text=email_text,
        subject=subject,
        tone=tone,
        instructions=instructions,
        sender_name=sender_name,
        sender_title=sender_title,
        company=company,
    )
    response = ai.chat(messages, temperature=0.4, max_tokens=1400)
    if not response.content:
        raise AIServiceError("ai_bad_response", "The AI provider returned an empty email reply.", 502)
    reply_subject, body = parse_reply(response.content, _fallback_subject(subject))
    return {"subject": reply_subject, "body": body, "tone": tone, "usage": response.usage}
