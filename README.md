# 🕷️ Scrapify

A multi-tenant, LLM-powered web scraping platform. Point it at any URL and it
scrapes every corner — text, headings, links, images, tables, metadata,
JSON-LD — across every same-origin page, and hands the results back as
**.txt, .md, .json, and .html** (or one zip of all four).

Scrapify follows the **Ponytail** rule of software design: *deletion over
addition, boring over clever.*

## Two ways to scrape

| Mode | Endpoint | What it does |
|---|---|---|
| **Field Extraction (v1)** | `POST /api/scrape` | Define the fields you want in plain English; an LLM (Groq) extracts them from one page into structured JSON. Synchronous. |
| **Deep Crawl (v2)** | `POST /api/v2/scrapes` | Crawls the whole site (bounded by `max_depth` / `max_pages`), extracts everything from every page, exports in four formats. Runs as a background job. |

Both fetch statically first (httpx) and hot-swap to a **pooled headless
Chromium** when a page is JavaScript-rendered — one shared browser across all
requests, not one launch per fetch.

## 🚀 Quick start

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   playwright install chromium
   ```
2. Create a `.env` with your Groq key (only needed for v1 field extraction):
   ```env
   GROQ_API_KEY=gsk_your_api_key_here
   ```
3. Run it:
   ```bash
   python api.py
   ```
4. Open `http://localhost:8000`, paste a URL, and hit **Scrape site**.

The UI is a React + TypeScript app (source in `frontend/`, prebuilt into
`static/app/` so no Node toolchain is needed to run the server). To hack on it:

```bash
cd frontend
npm install
npm run dev     # dev server with API proxy to :8000
npm run build   # type-checks and rebuilds static/app/
```

The previous zero-build page is still served at `/legacy`.

If Playwright's own Chromium download isn't available, point Scrapify at any
installed Chromium binary: `SCRAPIFY_CHROMIUM_PATH=/path/to/chrome`.

## 🔑 Multi-tenancy

Every job and artifact is stored per tenant. Provision a workspace and use its
key in the `X-API-Key` header:

```bash
curl -X POST localhost:8000/api/v2/tenants -H "Content-Type: application/json" \
     -d '{"name": "acme"}'
# => {"tenant_id": "...", "name": "acme", "api_key": "sk_..."}
```

Requests **without** a key run under a built-in default tenant — which is how
every pre-tenancy client keeps working unchanged. Tenants can never see each
other's jobs, even with a valid job id.

Storage is SQLite out of the box (`scrapify.db`); set `DATABASE_URL` to a
Postgres URL (e.g. `postgresql+asyncpg://...`) for production.

## 🌊 Deep crawl API

```bash
# 1. Start a crawl (202 Accepted)
curl -X POST localhost:8000/api/v2/scrapes -H "Content-Type: application/json" \
     -d '{"url": "https://example.com", "max_depth": 2, "max_pages": 25}'
# => {"job_id": "abc123", "status": "queued"}

# 2. Poll progress
curl localhost:8000/api/v2/scrapes/abc123
# => {"status": "running", "pages_crawled": 7, ...}

# 3. Download results in any format
curl localhost:8000/api/v2/scrapes/abc123/export?format=markdown
curl localhost:8000/api/v2/scrapes/abc123/export?format=zip -o export.zip
```

Formats: `text`, `markdown`, `json`, `html`, `zip`. Crawling is same-origin
BFS with per-URL dedup, capped at depth 5 / 200 pages per job.

## 🧬 End-to-end type safety

The Pydantic models in `api.py` are the single source of truth for the API
contract. TypeScript definitions are generated from the OpenAPI spec, and the
frontend talks through a typed client:

```bash
python scripts/generate_types.py   # regenerate static/types/api.d.ts
npx tsc --noEmit                   # type-check the frontend client
```

## 🧪 Tests

```bash
python -m pytest tests/
```

`tests/test_v1_contract.py` is the backward-compatibility gate: it pins the
exact v1 wire format and must stay green through any refactor. The rest cover
the data layer (tenant isolation), the crawl engine, and the v2 job lifecycle.

## 🧠 AI Agent Configuration (Ponytail)

This repository contains an `AGENTS.md` and `.cursorrules` file enforcing the
**Ponytail** coding rules: any AI agent that opens this repository adopts a
lazy, token-optimizing, YAGNI mindset when modifying the code.

## 🔮 Future plans

1. **Agentic loops:** click pagination/"Next" buttons until a condition is met.
2. **Stealth:** Playwright stealth plugins for advanced bot-protection walls.
3. **Distributed workers:** swap the in-process job runner for a shared queue
   behind the same repository interface.
4. **Agentic reasoning:** have the LLM drive the browser (open tabs/modals)
   before extracting.
