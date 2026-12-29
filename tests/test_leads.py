"""CRM lead REST API tests."""

from __future__ import annotations

import pytest

from tests.helpers import create_lead, make_test_app


def test_create_lead_and_appears_in_crm(client):
    lead = create_lead(client)
    assert lead["id"] > 0
    assert lead["name"] == "Rahul Sharma"
    assert lead["status"] == "New"
    assert lead["created_at"].endswith("Z")

    listing = client.get("/api/leads").get_json()["data"]
    assert listing["count"] == 1
    assert listing["leads"][0]["id"] == lead["id"]
    assert listing["leads"][0]["company"] == "ABC Constructions"


def test_create_lead_minimal_defaults(client):
    response = client.post("/api/leads", json={"name": "  Priya Nair  "})
    assert response.status_code == 201
    lead = response.get_json()["data"]["lead"]
    assert lead["name"] == "Priya Nair"
    assert lead["email"] is None
    assert lead["company"] is None
    assert lead["requirements"] is None
    assert lead["status"] == "New"


def test_email_domain_is_normalised_and_invalid_email_rejected(client):
    lead = create_lead(client, email="  Rahul@Example.COM ")
    assert lead["email"] == "Rahul@example.com"

    for bad in ("not-an-email", "a@b", "a b@c.com", "@example.com", "x@.com"):
        response = client.post("/api/leads", json={"name": "Test", "email": bad})
        assert response.status_code == 400, bad
        error = response.get_json()["error"]
        assert error["field"] == "email"
        assert error["code"] == "validation_error"


@pytest.mark.parametrize(
    "payload, field",
    [
        ({}, "name"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 121}, "name"),
        ({"name": 12345}, "name"),
        ({"name": "Valid", "status": "Won"}, "status"),
        ({"name": "Valid", "company": "c" * 161}, "company"),
        ({"name": "Valid", "requirements": "r" * 4001}, "requirements"),
        ({"name": "Valid", "nmae": "typo"}, "nmae"),
        ({"name": "Valid", "id": 99}, "id"),
    ],
)
def test_create_lead_validation_errors(client, payload, field):
    response = client.post("/api/leads", json=payload)
    assert response.status_code == 400
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["field"] == field
    assert client.get("/api/leads").get_json()["data"]["count"] == 0


def test_list_leads_filter_by_status_and_search(client):
    a = create_lead(client, name="Rahul Sharma", email="rahul.sharma@abc.example", company="ABC Constructions", status="New")
    b = create_lead(client, name="Priya Nair", email="priya@nairinteriors.example", company="Nair Interiors", status="Qualified")
    c = create_lead(client, name="Rahul Verma", email="rahul.verma@xyz.example", company="XYZ Retail", status="New")

    def names(query: str) -> list[str]:
        response = client.get(f"/api/leads{query}")
        assert response.status_code == 200
        return sorted(lead["name"] for lead in response.get_json()["data"]["leads"])

    assert names("?status=New") == ["Rahul Sharma", "Rahul Verma"]
    assert names("?status=qualified") == ["Priya Nair"]  # case-insensitive filter
    assert names("?search=rahul") == ["Rahul Sharma", "Rahul Verma"]
    assert names("?search=interiors") == ["Priya Nair"]
    assert names("?search=abc") == ["Rahul Sharma"]
    assert names("?status=New&search=verma") == ["Rahul Verma"]
    assert names("?search=does-not-exist") == []

    detail = client.get("/api/leads").get_json()["data"]
    assert detail["statuses"] == ["New", "Contacted", "Qualified", "Converted"]
    assert {lead["id"] for lead in detail["leads"]} == {a["id"], b["id"], c["id"]}


def test_search_treats_like_wildcards_literally(client):
    create_lead(client, name="100% Real Estate")
    create_lead(client, name="Normal Customer")
    response = client.get("/api/leads?search=%25")  # URL-encoded '%'
    assert response.status_code == 200
    leads = response.get_json()["data"]["leads"]
    assert [lead["name"] for lead in leads] == ["100% Real Estate"]


def test_list_leads_invalid_status_filter(client):
    response = client.get("/api/leads?status=Unknown")
    assert response.status_code == 400
    assert response.get_json()["error"]["field"] == "status"


def test_get_single_lead_and_not_found(client):
    lead = create_lead(client)
    response = client.get(f"/api/leads/{lead['id']}")
    assert response.status_code == 200
    assert response.get_json()["data"]["lead"]["id"] == lead["id"]

    missing = client.get("/api/leads/9999")
    assert missing.status_code == 404
    assert missing.get_json()["error"]["code"] == "not_found"


def test_update_lead_partial_and_status_change(client):
    lead = create_lead(client)

    response = client.patch(f"/api/leads/{lead['id']}", json={"status": "qualified"})
    assert response.status_code == 200
    updated = response.get_json()["data"]["lead"]
    assert updated["status"] == "Qualified"
    assert updated["name"] == "Rahul Sharma"  # untouched
    assert updated["email"] == lead["email"]

    response = client.put(
        f"/api/leads/{lead['id']}",
        json={"company": "ABC Constructions Pvt Ltd", "requirements": "Website + SEO", "email": ""},
    )
    assert response.status_code == 200
    updated = response.get_json()["data"]["lead"]
    assert updated["company"] == "ABC Constructions Pvt Ltd"
    assert updated["requirements"] == "Website + SEO"
    assert updated["email"] is None
    assert updated["status"] == "Qualified"

    # Persisted, not just echoed
    stored = client.get(f"/api/leads/{lead['id']}").get_json()["data"]["lead"]
    assert stored == updated


def test_update_lead_validation_and_missing(client):
    lead = create_lead(client)
    lead_id = lead["id"]

    assert client.patch(f"/api/leads/{lead_id}", json={}).status_code == 400
    assert client.patch(f"/api/leads/{lead_id}", json={"status": "Bogus"}).status_code == 400
    assert client.patch(f"/api/leads/{lead_id}", json={"name": ""}).status_code == 400
    assert client.patch(f"/api/leads/{lead_id}", json={"unknown": 1}).status_code == 400
    assert client.patch(f"/api/leads/{lead_id}", json={"email": "bad"}).status_code == 400
    assert client.patch("/api/leads/9999", json={"status": "New"}).status_code == 404

    # Nothing was changed by the rejected requests
    stored = client.get(f"/api/leads/{lead_id}").get_json()["data"]["lead"]
    assert stored == lead


def test_delete_lead(client):
    lead = create_lead(client)
    lead_id = lead["id"]

    response = client.delete(f"/api/leads/{lead_id}")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["id"] == lead_id
    assert data["deleted"]["name"] == "Rahul Sharma"

    assert client.get(f"/api/leads/{lead_id}").status_code == 404
    assert client.get("/api/leads").get_json()["data"]["count"] == 0
    assert client.delete(f"/api/leads/{lead_id}").status_code == 404


@pytest.mark.parametrize("method", ["post", "patch"])
def test_malformed_and_non_object_json(client, method):
    url = "/api/leads"
    if method == "patch":
        url = f"/api/leads/{create_lead(client)['id']}"
    response = getattr(client, method)(url, data="{not json", content_type="application/json")
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "validation_error"

    response = getattr(client, method)(url, json=["a", "list"])
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "validation_error"

    response = getattr(client, method)(url, data="name=x", content_type="text/plain")
    assert response.status_code == 400


def test_leads_persist_across_app_restart(tmp_path):
    first_client = make_test_app(tmp_path, api_key="").test_client()
    created = create_lead(first_client, name="Persistent Customer")
    created = first_client.get(f"/api/leads/{created['id']}").get_json()["data"]["lead"]

    # Simulate a server restart: brand-new Flask app on the same SQLite file.
    second_client = make_test_app(tmp_path, api_key="").test_client()
    listing = second_client.get("/api/leads").get_json()["data"]
    assert listing["count"] == 1
    assert listing["leads"][0] == created
