"""Tenant-scoped data access. Every job/artifact query requires a tenant_id,
so no code path can read another tenant's data by accident."""
import os
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from .models import Base, JobArtifact, ScrapeJob, Tenant, utcnow

# Requests without an X-API-Key header map to this built-in tenant, which is
# what keeps the pre-tenancy v1 API working unchanged.
DEFAULT_TENANT_NAME = "default"
DEFAULT_API_KEY = "default"


class Repository:
    def __init__(self, database_url: str | None = None):
        url = database_url or os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./scrapify.db")
        self.engine = create_async_engine(url)
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with self.session() as s:
            existing = await s.scalar(select(Tenant).where(Tenant.api_key == DEFAULT_API_KEY))
            if existing is None:
                s.add(Tenant(name=DEFAULT_TENANT_NAME, api_key=DEFAULT_API_KEY))
                await s.commit()

    async def close(self) -> None:
        await self.engine.dispose()

    # --- tenants ---

    async def create_tenant(self, name: str) -> Tenant:
        tenant = Tenant(name=name, api_key=f"sk_{secrets.token_urlsafe(24)}")
        async with self.session() as s:
            s.add(tenant)
            await s.commit()
        return tenant

    async def resolve_tenant(self, api_key: str | None) -> Tenant | None:
        """Map an API key to its tenant; no key means the default tenant."""
        async with self.session() as s:
            return await s.scalar(
                select(Tenant).where(Tenant.api_key == (api_key or DEFAULT_API_KEY))
            )

    # --- jobs ---

    async def create_job(self, tenant_id: str, url: str, kind: str, params: dict) -> ScrapeJob:
        job = ScrapeJob(tenant_id=tenant_id, url=url, kind=kind, params=params)
        async with self.session() as s:
            s.add(job)
            await s.commit()
        return job

    async def get_job(self, job_id: str, tenant_id: str) -> ScrapeJob | None:
        async with self.session() as s:
            return await s.scalar(
                select(ScrapeJob).where(ScrapeJob.id == job_id, ScrapeJob.tenant_id == tenant_id)
            )

    async def update_job(self, job_id: str, **fields) -> None:
        if fields.get("status") in ("completed", "failed"):
            fields.setdefault("completed_at", utcnow())
        async with self.session() as s:
            job = await s.get(ScrapeJob, job_id)
            for key, value in fields.items():
                setattr(job, key, value)
            await s.commit()

    # --- artifacts ---

    async def add_artifact(self, job_id: str, tenant_id: str, format: str, content: str) -> None:
        async with self.session() as s:
            s.add(JobArtifact(job_id=job_id, tenant_id=tenant_id, format=format, content=content))
            await s.commit()

    async def get_artifact(self, job_id: str, tenant_id: str, format: str) -> JobArtifact | None:
        async with self.session() as s:
            return await s.scalar(
                select(JobArtifact).where(
                    JobArtifact.job_id == job_id,
                    JobArtifact.tenant_id == tenant_id,
                    JobArtifact.format == format,
                )
            )

    async def list_artifact_formats(self, job_id: str, tenant_id: str) -> list[str]:
        async with self.session() as s:
            rows = await s.scalars(
                select(JobArtifact.format).where(
                    JobArtifact.job_id == job_id, JobArtifact.tenant_id == tenant_id
                )
            )
            return sorted(rows)
