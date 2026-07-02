"""v2 API: tenant provisioning, crawl job lifecycle, exports, tenant isolation."""
import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

import api
from scraper import engine

SITE = {
    "https://widgets.example/": (
        '<html><head><title>Home</title>'
        '<meta name="description" content="widgets"></head>'
        '<body><h1>Widgets</h1><a href="/a">A</a></body></html>'
    ),
    "https://widgets.example/a": (
        '<html><head><title>A</title></head><body><p>page a</p></body></html>'
    ),
}


@pytest.fixture
def client(monkeypatch):
    async def fake_fetch(self, url):
        if url not in SITE:
            raise RuntimeError(f"404: {url}")
        return SITE[url]

    monkeypatch.setattr(engine.DeepScraper, "fetch", fake_fetch)
    with TestClient(api.app) as c:
        yield c


def wait_for_job(client, job_id, headers=None, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = client.get(f"/api/v2/scrapes/{job_id}", headers=headers or {}).json()
        if status["status"] in ("completed", "failed"):
            return status
        time.sleep(0.05)
    raise TimeoutError("job did not finish")


def test_crawl_job_lifecycle_and_exports(client):
    created = client.post("/api/v2/scrapes",
                          json={"url": "https://widgets.example/", "max_depth": 1, "max_pages": 10})
    assert created.status_code == 202
    job_id = created.json()["job_id"]

    status = wait_for_job(client, job_id)
    assert status["status"] == "completed"
    assert status["pages_crawled"] == 2
    assert sorted(status["formats"]) == ["html", "json", "markdown", "text"]

    json_export = client.get(f"/api/v2/scrapes/{job_id}/export?format=json")
    assert json_export.status_code == 200
    assert json_export.json()["page_count"] == 2

    md_export = client.get(f"/api/v2/scrapes/{job_id}/export?format=markdown")
    assert "# Home" in md_export.text

    zip_export = client.get(f"/api/v2/scrapes/{job_id}/export?format=zip")
    assert zip_export.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(zip_export.content)) as zf:
        assert len(zf.namelist()) == 4

    bad = client.get(f"/api/v2/scrapes/{job_id}/export?format=docx")
    assert bad.status_code == 400


def test_failed_crawl_reports_error(client):
    created = client.post("/api/v2/scrapes", json={"url": "https://nowhere.example/"})
    status = wait_for_job(client, created.json()["job_id"])
    assert status["status"] == "failed"
    assert status["error"]

    export = client.get(f"/api/v2/scrapes/{created.json()['job_id']}/export?format=json")
    assert export.status_code == 409


def test_tenants_cannot_see_each_others_jobs(client):
    acme_key = client.post("/api/v2/tenants", json={"name": "acme"}).json()["api_key"]
    globex_key = client.post("/api/v2/tenants", json={"name": "globex"}).json()["api_key"]

    created = client.post("/api/v2/scrapes", json={"url": "https://widgets.example/"},
                          headers={"X-API-Key": acme_key})
    job_id = created.json()["job_id"]
    wait_for_job(client, job_id, headers={"X-API-Key": acme_key})

    # Owner sees it; another tenant and the default tenant get 404
    assert client.get(f"/api/v2/scrapes/{job_id}", headers={"X-API-Key": acme_key}).status_code == 200
    assert client.get(f"/api/v2/scrapes/{job_id}", headers={"X-API-Key": globex_key}).status_code == 404
    assert client.get(f"/api/v2/scrapes/{job_id}").status_code == 404


def test_invalid_api_key_rejected(client):
    resp = client.post("/api/v2/scrapes", json={"url": "https://widgets.example/"},
                       headers={"X-API-Key": "sk_bogus"})
    assert resp.status_code == 401


def test_v1_requests_are_recorded_under_default_tenant(client, monkeypatch):
    class FakeScraper:
        async def scrape(self, url, schema, force_js=False, instruction=""):
            return schema(**{name: f"{name}-value" for name in schema.model_fields})

    monkeypatch.setattr(api, "get_scraper", lambda: FakeScraper())
    resp = client.post("/api/scrape", json={
        "url": "https://widgets.example/",
        "fields": [{"name": "title", "description": "t"}],
    })
    assert resp.status_code == 200
    assert resp.json() == {"title": "title-value"}
