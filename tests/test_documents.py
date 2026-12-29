"""Document Intelligence tests: upload, extraction, key dates/amounts, AI summary."""

from __future__ import annotations

import io
from pathlib import Path

from tests.helpers import text_response

SAMPLE_TEXT = (
    "PROPOSAL FOR WEBSITE REDESIGN\n"
    "Prepared for ABC Constructions on 2026-01-15.\n"
    "Project cost: Rs. 50,000 plus GST. An advance of $1,200.50 is due on 15 February 2026.\n"
    "Final delivery deadline: March 3, 2026. Please confirm acceptance by 20/01/2026.\n"
)


def build_pdf(text: str) -> bytes:
    """Create a tiny valid single-page PDF containing `text` (Helvetica, no compression)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 11 Tf 40 750 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def upload(client, data: bytes, filename: str, field: str = "file"):
    return client.post(
        "/api/documents",
        data={field: (io.BytesIO(data), filename)},
        content_type="multipart/form-data",
    )


def test_upload_text_document_extracts_text_dates_and_amounts(client):
    response = upload(client, SAMPLE_TEXT.encode("utf-8"), "proposal.txt")
    assert response.status_code == 201, response.get_json()
    doc = response.get_json()["data"]["document"]
    assert doc["id"] == 1
    assert doc["filename"] == "proposal.txt"
    assert doc["file_type"] == "txt"
    assert doc["size_bytes"] == len(SAMPLE_TEXT.encode("utf-8"))
    assert doc["analysis_status"] == "extracted"
    assert doc["summary"] is None
    assert "extracted_text" not in doc

    date_values = [item["value"] for item in doc["key_dates"]]
    assert "2026-01-15" in date_values
    assert "15 February 2026" in date_values
    assert "March 3, 2026" in date_values
    assert "20/01/2026" in date_values
    assert all(item["context"] for item in doc["key_dates"])

    amount_values = [item["value"] for item in doc["key_amounts"]]
    assert "Rs. 50,000" in amount_values
    assert "$1,200.50" in amount_values

    detail = client.get("/api/documents/1").get_json()["data"]["document"]
    assert "PROPOSAL FOR WEBSITE REDESIGN" in detail["extracted_text"]
    assert "Rs. 50,000" in detail["extracted_text"]

    listing = client.get("/api/documents").get_json()["data"]
    assert listing["count"] == 1
    assert "extracted_text" not in listing["documents"][0]


def test_upload_pdf_document_and_delete_removes_file(client, app):
    pdf_bytes = build_pdf("Invoice INV-204 dated 2026-01-15 for Rs. 50,000. Payment due on 15 February 2026.")
    response = upload(client, pdf_bytes, "invoice.pdf")
    assert response.status_code == 201, response.get_json()
    doc = response.get_json()["data"]["document"]
    assert doc["file_type"] == "pdf"
    assert doc["filename"] == "invoice.pdf"
    dates = [item["value"] for item in doc["key_dates"]]
    assert "2026-01-15" in dates and "15 February 2026" in dates
    assert "Rs. 50,000" in [item["value"] for item in doc["key_amounts"]]

    detail = client.get(f"/api/documents/{doc['id']}").get_json()["data"]["document"]
    assert "Invoice INV-204" in detail["extracted_text"]

    upload_dir = Path(app.config["UPLOAD_FOLDER"])
    stored_files = list(upload_dir.iterdir())
    assert len(stored_files) == 1
    assert stored_files[0].suffix == ".pdf"

    deleted = client.delete(f"/api/documents/{doc['id']}")
    assert deleted.status_code == 200
    assert deleted.get_json()["data"]["deleted"] is True
    assert client.get(f"/api/documents/{doc['id']}").status_code == 404
    assert list(upload_dir.iterdir()) == []
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 404


def test_markdown_is_accepted_as_text(client):
    response = upload(client, b"# Notes\nDeadline is 2026-12-01. Budget: USD 2,500.", "notes.md")
    assert response.status_code == 201
    doc = response.get_json()["data"]["document"]
    assert doc["file_type"] == "txt"
    assert doc["filename"] == "notes.md"
    assert "2026-12-01" in [d["value"] for d in doc["key_dates"]]
    assert "USD 2,500" in [a["value"] for a in doc["key_amounts"]]


def test_filename_is_sanitised(client, app):
    response = upload(client, b"Hello 2026-05-01", "../../evil.txt")
    assert response.status_code == 201
    doc = response.get_json()["data"]["document"]
    assert doc["filename"] == "evil.txt"
    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    stored = list(upload_dir.iterdir())
    assert len(stored) == 1
    assert stored[0].resolve().parent == upload_dir


def test_upload_validation_errors(client, app):
    # No file part
    response = client.post("/api/documents", data={}, content_type="multipart/form-data")
    assert response.status_code == 400
    assert response.get_json()["error"]["field"] == "file"

    for filename, payload, fragment in [
        ("virus.exe", b"MZ binary", "Unsupported file type"),
        ("empty.txt", b"", "empty"),
        ("blank.txt", b"   \n\n  ", "No readable text"),
        ("fake.pdf", b"this is definitely not a pdf", "PDF"),
        ("binary.txt", b"\x00\x01\x02\x03binary", "binary"),
    ]:
        response = upload(client, payload, filename)
        assert response.status_code == 400, (filename, response.get_json())
        error = response.get_json()["error"]
        assert error["field"] == "file"
        assert fragment.lower() in error["message"].lower(), (filename, error["message"])

    assert client.get("/api/documents").get_json()["data"]["count"] == 0
    assert list(Path(app.config["UPLOAD_FOLDER"]).iterdir()) == []


def test_upload_respects_size_limit(client, app):
    app.config["MAX_CONTENT_LENGTH"] = 2048
    response = upload(client, b"a" * 5000, "big.txt")
    assert response.status_code == 413
    error = response.get_json()["error"]
    assert error["code"] == "payload_too_large"
    assert client.get("/api/documents").get_json()["data"]["count"] == 0


def test_summarize_without_api_key_returns_clear_error(client):
    doc = upload(client, SAMPLE_TEXT.encode("utf-8"), "proposal.txt").get_json()["data"]["document"]
    response = client.post(f"/api/documents/{doc['id']}/summarize")
    assert response.status_code == 503
    error = response.get_json()["error"]
    assert error["code"] == "ai_not_configured"
    assert "AI_API_KEY" in error["message"]

    unchanged = client.get(f"/api/documents/{doc['id']}").get_json()["data"]["document"]
    assert unchanged["summary"] is None
    assert unchanged["analysis_status"] == "extracted"

    activities = client.get("/api/activities?tool=summarize_document").get_json()["data"]["activities"]
    assert len(activities) == 1
    assert activities[0]["status"] == "error"
    assert "AI_API_KEY" in activities[0]["error_message"]


def test_summarize_with_ai_saves_summary_and_logs_activity(ai_client, fake_ai):
    doc = upload(ai_client, SAMPLE_TEXT.encode("utf-8"), "proposal.txt").get_json()["data"]["document"]
    summary = "- Website redesign proposal for ABC Constructions.\n- Total cost Rs. 50,000 plus GST.\n- Delivery deadline March 3, 2026.\nBottom line: Confirm acceptance by 20/01/2026."
    ai = fake_ai([text_response(summary)])

    response = ai_client.post(f"/api/documents/{doc['id']}/summarize")
    assert response.status_code == 200, response.get_json()
    updated = response.get_json()["data"]["document"]
    assert updated["summary"] == summary
    assert updated["analysis_status"] == "summarized"

    # The document excerpt was sent to the model.
    prompt = ai.calls[0]["messages"][1]["content"]
    assert "proposal.txt" in prompt
    assert "Rs. 50,000" in prompt

    stored = ai_client.get(f"/api/documents/{doc['id']}").get_json()["data"]["document"]
    assert stored["summary"] == summary

    activities = ai_client.get("/api/activities?tool=summarize_document").get_json()["data"]["activities"]
    assert len(activities) == 1
    assert activities[0]["status"] == "success"
    assert f"document #{doc['id']}" in activities[0]["result_summary"]

    assert ai_client.post("/api/documents/9999/summarize").status_code == 404
