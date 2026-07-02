"""Golden contract test for the v1 API.

Pins the exact request/response shape of POST /api/scrape. This test must stay
green through every phase of the re-architecture: if it breaks, backward
compatibility broke.
"""
from typing import get_origin

import pytest
from fastapi.testclient import TestClient

import api


class FakeScraper:
    """Stands in for UnifiedScraper: fills every schema field deterministically."""

    async def scrape(self, url, schema, force_js=False, instruction=""):
        values = {}
        for name, field in schema.model_fields.items():
            if get_origin(field.annotation) is list:
                values[name] = [f"{name}-1", f"{name}-2"]
            else:
                values[name] = f"{name}-value"
        return schema(**values)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "get_scraper", lambda: FakeScraper())
    with TestClient(api.app) as c:
        yield c


def test_scrape_contract(client):
    """The exact v1 wire format: flat JSON keyed by the requested field names."""
    resp = client.post("/api/scrape", json={
        "url": "https://example.com",
        "instruction": "focus on the top items",
        "fields": [
            {"name": "title", "description": "the page title", "type": "string"},
            {"name": "headlines", "description": "list of headlines", "type": "list"},
        ],
    })
    assert resp.status_code == 200
    assert resp.json() == {
        "title": "title-value",
        "headlines": ["headlines-1", "headlines-2"],
    }


def test_scrape_defaults_and_string_type(client):
    """instruction is optional and type defaults to string."""
    resp = client.post("/api/scrape", json={
        "url": "https://example.com",
        "fields": [{"name": "summary", "description": "a summary"}],
    })
    assert resp.status_code == 200
    assert resp.json() == {"summary": "summary-value"}


def test_scrape_empty_fields_rejected(client):
    resp = client.post("/api/scrape", json={"url": "https://example.com", "fields": []})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Must provide at least one field to extract."


def test_scrape_error_becomes_500(client, monkeypatch):
    class BrokenScraper:
        async def scrape(self, *a, **kw):
            raise RuntimeError("boom")

    monkeypatch.setattr(api, "get_scraper", lambda: BrokenScraper())
    resp = client.post("/api/scrape", json={
        "url": "https://example.com",
        "fields": [{"name": "x", "description": "y"}],
    })
    assert resp.status_code == 500
    assert resp.json()["detail"] == "boom"


def test_root_serves_frontend(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
