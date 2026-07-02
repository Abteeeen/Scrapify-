"""Data layer: tenant resolution and cross-tenant isolation."""
import pytest

from db import Repository


@pytest.fixture
async def repo(tmp_path):
    r = Repository(f"sqlite+aiosqlite:///{tmp_path}/db.sqlite")
    await r.init()
    yield r
    await r.close()


async def test_default_tenant_exists(repo):
    tenant = await repo.resolve_tenant(None)
    assert tenant is not None
    assert tenant.name == "default"


async def test_unknown_api_key_resolves_to_nothing(repo):
    assert await repo.resolve_tenant("sk_not_a_real_key") is None


async def test_created_tenant_resolves_by_key(repo):
    tenant = await repo.create_tenant("acme")
    assert tenant.api_key.startswith("sk_")
    resolved = await repo.resolve_tenant(tenant.api_key)
    assert resolved.id == tenant.id


async def test_jobs_and_artifacts_are_tenant_isolated(repo):
    acme = await repo.create_tenant("acme")
    globex = await repo.create_tenant("globex")

    job = await repo.create_job(acme.id, "https://example.com", "crawl", {"max_depth": 1})
    await repo.add_artifact(job.id, acme.id, "markdown", "# hello")

    # Owner sees everything
    assert (await repo.get_job(job.id, acme.id)).url == "https://example.com"
    assert (await repo.get_artifact(job.id, acme.id, "markdown")).content == "# hello"
    assert await repo.list_artifact_formats(job.id, acme.id) == ["markdown"]

    # Another tenant sees nothing, even with a valid job id
    assert await repo.get_job(job.id, globex.id) is None
    assert await repo.get_artifact(job.id, globex.id, "markdown") is None
    assert await repo.list_artifact_formats(job.id, globex.id) == []


async def test_job_status_lifecycle(repo):
    tenant = await repo.resolve_tenant(None)
    job = await repo.create_job(tenant.id, "https://example.com", "crawl", {})
    assert job.status == "queued"

    await repo.update_job(job.id, status="running")
    assert (await repo.get_job(job.id, tenant.id)).status == "running"

    await repo.update_job(job.id, status="completed", pages_crawled=5)
    done = await repo.get_job(job.id, tenant.id)
    assert done.status == "completed"
    assert done.pages_crawled == 5
    assert done.completed_at is not None
