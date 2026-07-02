// Typed API client. The types are generated from the backend's Pydantic
// models (scripts/generate_types.py) — one source of truth for the contract.
import type {
  CrawlRequest,
  FieldDefinition,
  JobCreated,
  JobStatus,
  ScrapeRequest,
  TenantCreated,
} from "../../static/types/api";

export type { CrawlRequest, FieldDefinition, JobCreated, JobStatus, TenantCreated };

export class ApiError extends Error {
  constructor(public status: number, detail: string) {
    super(detail);
  }
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; apiKey?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.apiKey) headers["X-API-Key"] = options.apiKey;

  const response = await fetch(path, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail =
      typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`;
    throw new ApiError(response.status, detail);
  }
  return data as T;
}

export type ExportFormat = "text" | "markdown" | "json" | "html" | "zip";

export interface CrawledPage {
  url: string;
  title: string;
  description: string;
  headings: { level: number; text: string }[];
  links: { href: string; text: string }[];
  images: { src: string; alt: string }[];
}

export interface CrawlExport {
  page_count: number;
  pages: CrawledPage[];
}

export const api = {
  scrape(body: ScrapeRequest, apiKey?: string): Promise<Record<string, string | string[]>> {
    return request("/api/scrape", { method: "POST", body, apiKey });
  },
  createCrawl(body: CrawlRequest, apiKey?: string): Promise<JobCreated> {
    return request("/api/v2/scrapes", { method: "POST", body, apiKey });
  },
  getCrawl(jobId: string, apiKey?: string): Promise<JobStatus> {
    return request(`/api/v2/scrapes/${jobId}`, { apiKey });
  },
  createTenant(name: string): Promise<TenantCreated> {
    return request("/api/v2/tenants", { method: "POST", body: { name } });
  },
  getCrawlJson(jobId: string, apiKey?: string): Promise<CrawlExport> {
    return request(`/api/v2/scrapes/${jobId}/export?format=json`, { apiKey });
  },

  async download(jobId: string, format: ExportFormat, apiKey?: string): Promise<void> {
    const headers: Record<string, string> = apiKey ? { "X-API-Key": apiKey } : {};
    const response = await fetch(`/api/v2/scrapes/${jobId}/export?format=${format}`, { headers });
    if (!response.ok) throw new ApiError(response.status, `Download failed (${response.status})`);
    const blob = await response.blob();
    const ext: Record<ExportFormat, string> = {
      text: "txt",
      markdown: "md",
      json: "json",
      html: "html",
      zip: "zip",
    };
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `scrapify-${jobId}.${ext[format]}`;
    link.click();
    URL.revokeObjectURL(link.href);
  },
};
