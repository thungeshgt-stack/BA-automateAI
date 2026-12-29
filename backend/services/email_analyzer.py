"""Rule-based email analysis: purpose/intent, urgency and sentiment.

This is deliberately deterministic (keyword and phrase scoring) so it works
with no API key and is fully unit-testable. It is always labelled
"rule_based" in API responses and in the UI; it is not an LLM output.
"""

from __future__ import annotations

import re

METHOD = "rule_based"

# (intent id, human label, keywords) — ordered by tie-break priority.
_INTENTS: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "complaint",
        "Complaint / service issue",
        (
            "complaint", "unhappy", "dissatisfied", "disappointed", "refund", "poor service",
            "bad service", "terrible", "frustrated", "frustrating", "damaged", "defective",
            "cancel my order", "cancel the order", "escalate", "unacceptable", "worst",
        ),
    ),
    (
        "quotation_request",
        "Quotation / pricing request",
        (
            "quotation", "quote", "pricing", "price list", "price", "cost estimate", "estimate",
            "how much", "proposal", "budget", "rate card", "rates", "cost",
        ),
    ),
    (
        "invoice_payment",
        "Invoice / payment",
        (
            "invoice", "payment", "bill", "billing", "receipt", "outstanding amount",
            "bank details", "purchase order", "remittance",
        ),
    ),
    (
        "meeting_request",
        "Meeting / call request",
        (
            "meeting", "schedule a call", "schedule a meeting", "set up a call", "appointment",
            "demo", "catch up", "available for a call", "calendar invite", "discuss",
        ),
    ),
    (
        "support_request",
        "Support / technical issue",
        (
            "not working", "doesn't work", "does not work", "error", "bug", "can't log in",
            "cannot log in", "unable to access", "technical issue", "trouble", "help with",
            "support", "crash", "reset password",
        ),
    ),
    (
        "partnership",
        "Partnership / collaboration",
        (
            "partnership", "partner with", "collaborate", "collaboration", "reseller",
            "affiliate", "joint venture", "distributor",
        ),
    ),
    (
        "order_request",
        "Order / purchase",
        (
            "place an order", "want to order", "would like to order", "purchase", "buy",
            "order the", "new order",
        ),
    ),
    (
        "follow_up",
        "Follow-up",
        (
            "following up", "follow up", "follow-up", "any update", "status update",
            "just checking in", "checking in", "reminder", "get back to me",
        ),
    ),
    (
        "information_request",
        "Information request",
        (
            "information", "more details", "more information", "brochure", "catalogue",
            "catalog", "learn more", "tell me about", "details about", "send details",
        ),
    ),
]

_HIGH_URGENCY = (
    "urgent", "urgently", "asap", "as soon as possible", "immediately", "immediate",
    "right away", "critical", "emergency", "time-sensitive", "time sensitive",
    "by end of day", "eod", "final notice", "overdue", "deadline today", "today itself",
    "need this today", "need it today", "at the earliest", "right now", "pressing",
)
_MEDIUM_URGENCY = (
    "soon", "this week", "tomorrow", "priority", "within 48 hours",
    "by friday", "by monday", "by tomorrow", "deadline", "expedite",
)
_LOW_URGENCY = (
    "not urgent", "no rush", "no hurry", "whenever", "when you get a chance",
    "at your convenience", "not time sensitive", "not time-sensitive",
)

_POSITIVE = (
    "thank", "thanks", "appreciate", "great", "excellent", "happy", "pleased",
    "looking forward", "love", "wonderful", "impressed", "satisfied", "kind",
)
_NEGATIVE = (
    "unhappy", "disappointed", "angry", "frustrated", "frustrating", "terrible", "worst",
    "refund", "complaint", "poor", "delay", "delayed", "late", "cancel", "problem",
    "damaged", "broken", "unacceptable", "dissatisfied", "issue",
)

_SUGGESTED_ACTIONS = {
    "complaint": "Acknowledge the issue sincerely, apologise, and propose a concrete resolution with a timeline.",
    "quotation_request": "Prepare a quotation for the requested scope and share pricing and validity clearly.",
    "invoice_payment": "Verify the invoice or payment details and confirm the current status.",
    "meeting_request": "Propose two or three specific time slots and confirm the agenda.",
    "support_request": "Reproduce or investigate the reported issue and reply with troubleshooting steps.",
    "partnership": "Review the partnership proposal and suggest a short call to discuss fit.",
    "order_request": "Confirm the order details (items, quantities, delivery) and share next steps.",
    "follow_up": "Reply with a clear status update on the matter they are following up about.",
    "information_request": "Send the requested information, brochure or details and offer a next step.",
    "general_inquiry": "Read the message carefully and reply with the information or next step requested.",
}

_WORD_RE = re.compile(r"[A-Za-z']+")


def _find_signals(text_lower: str, phrases: tuple[str, ...]) -> list[str]:
    return [p for p in phrases if re.search(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", text_lower)]


def _pick_intent(text_lower: str) -> tuple[str, str, list[str], str | None]:
    best: tuple[float, int, str, str, list[str]] | None = None
    for order, (intent_id, label, keywords) in enumerate(_INTENTS):
        matched = _find_signals(text_lower, keywords)
        if not matched:
            continue
        # Weight longer (more specific) phrases higher.
        score = sum(len(m.split()) + 0.25 for m in matched)
        if best is None or score > best[0]:
            best = (score, order, intent_id, label, matched)
    if best is None:
        return "general_inquiry", "General inquiry", [], None
    # "Subject:"-style greeting-only heuristics are unnecessary; return the best match.
    return best[2], best[3], best[4], _SUGGESTED_ACTIONS[best[2]]


def _first_sentences(text: str, limit: int = 240) -> str:
    """A compact extractive summary: opening sentences up to `limit` characters."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    if len(collapsed) <= limit:
        return collapsed
    sentences = re.split(r"(?<=[.!?])\s+", collapsed)
    out = ""
    for sentence in sentences:
        candidate = f"{out} {sentence}".strip()
        if len(candidate) > limit:
            break
        out = candidate
    if not out:
        out = collapsed[: limit - 1].rstrip() + "…"
    return out


def analyze_email_text(email_text: str, subject: str | None = None) -> dict:
    """Return a structured, rule-based analysis of an email."""
    body = (email_text or "").strip()
    subject_clean = (subject or "").strip()
    combined = f"{subject_clean}\n{body}" if subject_clean else body
    lower = combined.lower()

    intent, intent_label, signals, action = _pick_intent(lower)

    # Urgency: low-urgency phrases ("not urgent", "no rush") veto the others.
    low_hits = _find_signals(lower, _LOW_URGENCY)
    high_hits = _find_signals(lower, _HIGH_URGENCY)
    medium_hits = _find_signals(lower, _MEDIUM_URGENCY)
    if low_hits:
        urgency = "Low"
        reason = f"Contains low-urgency phrasing: {', '.join(low_hits)}"
    elif high_hits:
        urgency = "High"
        reason = f"Contains urgent phrasing: {', '.join(high_hits)}"
    elif medium_hits:
        urgency = "Medium"
        reason = f"Contains time-sensitive phrasing: {', '.join(medium_hits)}"
    elif intent == "complaint":
        urgency = "Medium"
        reason = "Complaint emails are treated as at least medium urgency"
    else:
        urgency = "Low"
        reason = "No urgent or time-sensitive wording detected"

    pos_hits = _find_signals(lower, _POSITIVE)
    neg_hits = _find_signals(lower, _NEGATIVE)
    if len(neg_hits) > len(pos_hits):
        sentiment = "Negative"
    elif len(pos_hits) > len(neg_hits):
        sentiment = "Positive"
    else:
        sentiment = "Neutral"

    words = _WORD_RE.findall(combined)
    key_signals: list[str] = []
    for item in signals + high_hits + medium_hits + low_hits + neg_hits + pos_hits:
        if item not in key_signals:
            key_signals.append(item)

    return {
        "intent": intent,
        "intent_label": intent_label,
        "urgency": urgency,
        "urgency_reason": reason,
        "sentiment": sentiment,
        "summary": _first_sentences(body or subject_clean),
        "suggested_action": action,
        "key_signals": key_signals[:12],
        "word_count": len(words),
        "method": METHOD,
    }
