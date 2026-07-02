import { FormEvent, useRef, useState } from "react";
import { api, ApiError, CrawlExport, FieldDefinition, JobStatus } from "./api";

type Mode = "crawl" | "extract";

interface SchemaField extends Required<FieldDefinition> {
  id: number;
}

const FORMATS = [
  { format: "zip", label: "Download all (.zip)", primary: true },
  { format: "markdown", label: ".md" },
  { format: "json", label: ".json" },
  { format: "text", label: ".txt" },
  { format: "html", label: ".html" },
] as const;

let fieldId = 2;

export default function App() {
  const [mode, setMode] = useState<Mode>("crawl");
  const [url, setUrl] = useState("");
  const [showOptions, setShowOptions] = useState(false);
  const [apiKey, setApiKey] = useState("");
  const [maxDepth, setMaxDepth] = useState(2);
  const [maxPages, setMaxPages] = useState(25);
  const [schema, setSchema] = useState<SchemaField[]>([
    { id: 0, name: "headlines", description: "A list of the main headlines or items on the page", type: "list" },
    { id: 1, name: "summary", description: "A one-sentence summary of what this page is about", type: "string" },
  ]);

  const [busy, setBusy] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [error, setError] = useState("");
  const [crawlResult, setCrawlResult] = useState<{ job: JobStatus; preview: CrawlExport } | null>(null);
  const [extractResult, setExtractResult] = useState<string>("");
  const runId = useRef(0);

  const key = apiKey.trim() || undefined;

  async function run(event: FormEvent) {
    event.preventDefault();
    if (!url.trim() || busy) return;
    const target = /^https?:\/\//i.test(url.trim()) ? url.trim() : `https://${url.trim()}`;
    const thisRun = ++runId.current;

    setBusy(true);
    setError("");
    setCrawlResult(null);
    setExtractResult("");
    try {
      if (mode === "crawl") {
        await runCrawl(target, thisRun);
      } else {
        await runExtract(target);
      }
    } catch (e) {
      if (runId.current === thisRun) {
        setError(e instanceof ApiError || e instanceof Error ? e.message : String(e));
      }
    } finally {
      if (runId.current === thisRun) {
        setBusy(false);
        setStatusText("");
      }
    }
  }

  async function runCrawl(target: string, thisRun: number) {
    setStatusText("Starting crawl…");
    const created = await api.createCrawl({ url: target, max_depth: maxDepth, max_pages: maxPages }, key);

    let job: JobStatus;
    for (;;) {
      job = await api.getCrawl(created.job_id, key);
      if (runId.current !== thisRun) return;
      if (job.status === "completed" || job.status === "failed") break;
      setStatusText(`Crawling — ${job.pages_crawled} page(s) captured so far…`);
      await new Promise((r) => setTimeout(r, 1000));
    }

    if (job.status === "failed") throw new Error(job.error ?? "Crawl failed");
    setStatusText("Preparing preview…");
    const preview = await api.getCrawlJson(job.job_id, key);
    if (runId.current !== thisRun) return;
    setCrawlResult({ job, preview });
  }

  async function runExtract(target: string) {
    const fields = schema.filter((f) => f.name.trim() && f.description.trim());
    if (fields.length === 0) throw new Error("Add at least one field with a name and description.");
    setStatusText("Extracting fields with the LLM…");
    const data = await api.scrape(
      { url: target, instruction: "", fields: fields.map(({ name, description, type }) => ({ name, description, type })) },
      key,
    );
    setExtractResult(JSON.stringify(data, null, 2));
  }

  function updateField(id: number, patch: Partial<SchemaField>) {
    setSchema((s) => s.map((f) => (f.id === id ? { ...f, ...patch } : f)));
  }

  return (
    <>
      <header className="brand">
        <h1>
          <span>●</span> Scrapify
        </h1>
        <small>static + JS rendering · every page · every format</small>
      </header>

      <section className="hero">
        <h2>Paste a URL. Get everything.</h2>
        <p>
          Scrapify crawls the whole site — text, links, images, tables, metadata — and hands it back
          as Markdown, JSON, text, or HTML.
        </p>
      </section>

      <form className="url-bar" onSubmit={run}>
        <input
          type="text"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://example.com"
          aria-label="URL to scrape"
          autoFocus
        />
        <button className="go-btn" type="submit" disabled={busy || !url.trim()}>
          {busy ? "Working…" : mode === "crawl" ? "Scrape site" : "Extract fields"}
        </button>
      </form>

      <div className="controls">
        <div className="segmented" role="tablist" aria-label="Mode">
          <button
            type="button"
            className={mode === "crawl" ? "active" : ""}
            onClick={() => setMode("crawl")}
          >
            Deep Crawl
          </button>
          <button
            type="button"
            className={mode === "extract" ? "active" : ""}
            onClick={() => setMode("extract")}
          >
            AI Field Extraction
          </button>
        </div>
        <button type="button" className="link-btn" onClick={() => setShowOptions((v) => !v)}>
          {showOptions ? "Hide options" : "Options"}
        </button>
      </div>

      {showOptions && (
        <div className="panel">
          <div className="option-grid">
            {mode === "crawl" && (
              <>
                <div className="field">
                  <label htmlFor="depth">Max depth</label>
                  <input
                    id="depth"
                    type="number"
                    min={0}
                    max={5}
                    value={maxDepth}
                    onChange={(e) => setMaxDepth(Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label htmlFor="pages">Max pages</label>
                  <input
                    id="pages"
                    type="number"
                    min={1}
                    max={200}
                    value={maxPages}
                    onChange={(e) => setMaxPages(Number(e.target.value))}
                  />
                </div>
              </>
            )}
            <div className="field">
              <label htmlFor="apikey">API key (optional)</label>
              <input
                id="apikey"
                type="password"
                placeholder="sk_… — empty = shared workspace"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
              />
            </div>
          </div>
        </div>
      )}

      {mode === "extract" && (
        <div className="panel">
          <h3>Fields to extract</h3>
          {schema.map((f) => (
            <div className="schema-row" key={f.id}>
              <input
                aria-label="Field name"
                placeholder="field name (e.g. price)"
                value={f.name}
                onChange={(e) => updateField(f.id, { name: e.target.value })}
              />
              <input
                aria-label="Field description"
                placeholder="what to extract, in plain English"
                value={f.description}
                onChange={(e) => updateField(f.id, { description: e.target.value })}
              />
              <select
                aria-label="Field type"
                value={f.type}
                onChange={(e) => updateField(f.id, { type: e.target.value })}
              >
                <option value="string">Text</option>
                <option value="list">List</option>
              </select>
              <button
                type="button"
                className="icon-btn"
                aria-label={`Remove ${f.name || "field"}`}
                onClick={() => setSchema((s) => (s.length > 1 ? s.filter((x) => x.id !== f.id) : s))}
              >
                ✕
              </button>
            </div>
          ))}
          <button
            type="button"
            className="add-btn"
            onClick={() =>
              setSchema((s) => [...s, { id: ++fieldId, name: "", description: "", type: "string" }])
            }
          >
            + Add field
          </button>
        </div>
      )}

      {busy && (
        <div className="status">
          <div className="spinner" aria-hidden="true" />
          {statusText}
        </div>
      )}

      {error && <div className="error-box">{error}</div>}

      {crawlResult && (
        <div className="panel">
          <div className="status">
            <span className="ok">✓ Done</span> {crawlResult.preview.page_count} page(s) captured
            from {new URL(crawlResult.job.url).hostname}
          </div>
          <div className="downloads">
            {FORMATS.map(({ format, label, ...rest }) => (
              <button
                key={format}
                type="button"
                className={"primary" in rest ? "dl-btn primary" : "dl-btn"}
                onClick={() =>
                  api.download(crawlResult.job.job_id, format, key).catch((e) => setError(e.message))
                }
              >
                {label}
              </button>
            ))}
          </div>
          <h3>Pages</h3>
          <ul className="page-list">
            {crawlResult.preview.pages.map((p) => (
              <li key={p.url}>
                <span className="title">{p.title || "(untitled)"}</span>
                <a href={p.url} target="_blank" rel="noreferrer">
                  {p.url}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}

      {extractResult && (
        <div className="panel">
          <h3>Extraction result</h3>
          <pre className="result">{extractResult}</pre>
        </div>
      )}

      <footer>
        Scrapify · <a href="/docs">API docs</a> · results are downloadable in txt, md, json &amp; html
      </footer>
    </>
  );
}
