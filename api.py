import json
import os
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, create_model
from typing import List

from db import Repository, Tenant
from scraper import UnifiedScraper
from scraper.engine import EXPORTERS, BrowserPool, DeepScraper, build_zip
from worker import JobRunner


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.repo = Repository()
    await app.state.repo.init()
    app.state.pool = BrowserPool()
    app.state.runner = JobRunner()
    yield
    await app.state.runner.shutdown()
    await app.state.pool.close()
    await app.state.repo.close()


app = FastAPI(title="Unified Scraper API", lifespan=lifespan)

# Lazily initialized scraper instance (uses GROQ_API_KEY from .env), so the
# app can be imported/served without a key until the first scrape
_scraper: UnifiedScraper | None = None

def get_scraper() -> UnifiedScraper:
    global _scraper
    if _scraper is None:
        _scraper = UnifiedScraper()
    return _scraper


async def get_tenant(request: Request, x_api_key: str | None = Header(default=None)) -> Tenant:
    """Resolve the caller's tenant from X-API-Key; no key means the default
    tenant, which is what keeps pre-tenancy clients working unchanged."""
    tenant = await request.app.state.repo.resolve_tenant(x_api_key)
    if tenant is None:
        raise HTTPException(status_code=401, detail="Invalid API key.")
    return tenant


# ---------------------------------------------------------------------------
# v1 API — contract frozen (see tests/test_v1_contract.py)
# ---------------------------------------------------------------------------

class FieldDefinition(BaseModel):
    name: str
    description: str
    type: str = "string" # can be 'string' or 'list'

class ScrapeRequest(BaseModel):
    url: str
    fields: List[FieldDefinition]
    instruction: str = ""

@app.post("/api/scrape")
async def api_scrape(request: ScrapeRequest, req: Request, tenant: Tenant = Depends(get_tenant)):
    if not request.fields:
        raise HTTPException(status_code=400, detail="Must provide at least one field to extract.")

    repo: Repository = req.app.state.repo
    job = await repo.create_job(
        tenant.id, request.url, "v1",
        {"fields": [f.model_dump() for f in request.fields], "instruction": request.instruction},
    )
    try:
        # Dynamically build a Pydantic Model from the requested fields
        # E.g., title=(str, Field(..., description="article title"))
        model_fields = {}
        for f in request.fields:
            if f.type == "list":
                model_fields[f.name] = (List[str], Field(..., description=f.description))
            else:
                model_fields[f.name] = (str, Field(..., description=f.description))

        DynamicSchema = create_model("DynamicSchema", **model_fields)

        # Run the unified scraper engine
        result = await get_scraper().scrape(
            url=request.url,
            schema=DynamicSchema,
            instruction=request.instruction
        )

        payload = result.model_dump()
        await repo.add_artifact(job.id, tenant.id, "json", json.dumps(payload, ensure_ascii=False))
        await repo.update_job(job.id, status="completed", pages_crawled=1)
        return payload

    except Exception as e:
        await repo.update_job(job.id, status="failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# v2 API — tenant-aware deep crawling with multi-format exports
# ---------------------------------------------------------------------------

class TenantCreateRequest(BaseModel):
    name: str

class TenantCreated(BaseModel):
    tenant_id: str
    name: str
    api_key: str

class CrawlRequest(BaseModel):
    url: str
    max_depth: int = Field(default=2, ge=0, le=5)
    max_pages: int = Field(default=25, ge=1, le=200)

class JobCreated(BaseModel):
    job_id: str
    status: str

class JobStatus(BaseModel):
    job_id: str
    url: str
    kind: str
    status: str
    pages_crawled: int
    formats: List[str]
    error: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


@app.post("/api/v2/tenants", response_model=TenantCreated)
async def create_tenant(request: TenantCreateRequest, req: Request) -> TenantCreated:
    tenant = await req.app.state.repo.create_tenant(request.name)
    return TenantCreated(tenant_id=tenant.id, name=tenant.name, api_key=tenant.api_key)


async def _run_crawl_job(repo: Repository, pool: BrowserPool, job_id: str, tenant_id: str,
                         url: str, max_depth: int, max_pages: int) -> None:
    await repo.update_job(job_id, status="running")
    try:
        async def on_progress(count: int):
            await repo.update_job(job_id, pages_crawled=count)

        scraper = DeepScraper(pool=pool)
        pages = await scraper.crawl(url, max_depth=max_depth, max_pages=max_pages,
                                    on_progress=on_progress)
        for fmt, exporter in EXPORTERS.items():
            await repo.add_artifact(job_id, tenant_id, fmt, exporter(pages))
        await repo.update_job(job_id, status="completed", pages_crawled=len(pages))
    except Exception as e:
        await repo.update_job(job_id, status="failed", error=str(e))


@app.post("/api/v2/scrapes", response_model=JobCreated, status_code=202)
async def create_crawl(request: CrawlRequest, req: Request,
                       tenant: Tenant = Depends(get_tenant)) -> JobCreated:
    repo: Repository = req.app.state.repo
    job = await repo.create_job(tenant.id, request.url, "crawl",
                                {"max_depth": request.max_depth, "max_pages": request.max_pages})
    req.app.state.runner.submit(
        _run_crawl_job(repo, req.app.state.pool, job.id, tenant.id,
                       request.url, request.max_depth, request.max_pages)
    )
    return JobCreated(job_id=job.id, status=job.status)


@app.get("/api/v2/scrapes/{job_id}", response_model=JobStatus)
async def get_crawl(job_id: str, req: Request, tenant: Tenant = Depends(get_tenant)) -> JobStatus:
    repo: Repository = req.app.state.repo
    job = await repo.get_job(job_id, tenant.id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return JobStatus(
        job_id=job.id, url=job.url, kind=job.kind, status=job.status,
        pages_crawled=job.pages_crawled,
        formats=await repo.list_artifact_formats(job.id, tenant.id),
        error=job.error, created_at=job.created_at, completed_at=job.completed_at,
    )


_MEDIA_TYPES = {
    "text": ("text/plain; charset=utf-8", "txt"),
    "markdown": ("text/markdown; charset=utf-8", "md"),
    "json": ("application/json", "json"),
    "html": ("text/html; charset=utf-8", "html"),
}

@app.get("/api/v2/scrapes/{job_id}/export")
async def export_crawl(job_id: str, req: Request, format: str = "json",
                       tenant: Tenant = Depends(get_tenant)) -> Response:
    repo: Repository = req.app.state.repo
    job = await repo.get_job(job_id, tenant.id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != "completed":
        raise HTTPException(status_code=409, detail=f"Job is {job.status}, not completed.")

    if format == "zip":
        artifacts = {}
        for fmt in await repo.list_artifact_formats(job_id, tenant.id):
            artifacts[fmt] = (await repo.get_artifact(job_id, tenant.id, fmt)).content
        return Response(content=build_zip(artifacts), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="scrapify-{job_id}.zip"'})

    if format not in _MEDIA_TYPES:
        raise HTTPException(status_code=400,
                            detail=f"Unknown format '{format}'. Use one of: text, markdown, json, html, zip.")
    artifact = await repo.get_artifact(job_id, tenant.id, format)
    if artifact is None:
        raise HTTPException(status_code=404, detail=f"No '{format}' artifact for this job.")
    media_type, ext = _MEDIA_TYPES[format]
    return Response(content=artifact.content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="scrapify-{job_id}.{ext}"'})


# Serve the frontend: the built React app when present (frontend/ → static/app),
# otherwise the original zero-build page
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
async def root():
    if os.path.exists("static/app/index.html"):
        return FileResponse("static/app/index.html")
    return FileResponse("static/index.html")

@app.get("/legacy")
async def legacy():
    return FileResponse("static/index.html")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
