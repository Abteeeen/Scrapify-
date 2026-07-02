// @ts-check
/**
 * Typed API client. The types come from static/types/api.d.ts, which is
 * generated from the backend's Pydantic models (scripts/generate_types.py) —
 * one source of truth for both sides of the wire.
 *
 * Validate with: npx tsc --noEmit
 */

/** @typedef {import('./types/api').ScrapeRequest} ScrapeRequest */
/** @typedef {import('./types/api').CrawlRequest} CrawlRequest */
/** @typedef {import('./types/api').JobCreated} JobCreated */
/** @typedef {import('./types/api').JobStatus} JobStatus */
/** @typedef {import('./types/api').TenantCreated} TenantCreated */

export class ApiError extends Error {
    /**
     * @param {number} status
     * @param {string} detail
     */
    constructor(status, detail) {
        super(detail);
        this.status = status;
    }
}

/**
 * @param {string} path
 * @param {{method?: string, body?: unknown, apiKey?: string}} [options]
 * @returns {Promise<any>}
 */
async function request(path, { method = "GET", body, apiKey } = {}) {
    /** @type {Record<string, string>} */
    const headers = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (apiKey) headers["X-API-Key"] = apiKey;

    const response = await fetch(path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        const detail = typeof data.detail === "string"
            ? data.detail
            : `Request failed with status ${response.status}`;
        throw new ApiError(response.status, detail);
    }
    return data;
}

export const scrapify = {
    /**
     * v1: single-page LLM field extraction (synchronous).
     * @param {ScrapeRequest} body
     * @param {string} [apiKey]
     * @returns {Promise<Record<string, string | string[]>>}
     */
    scrape(body, apiKey) {
        return request("/api/scrape", { method: "POST", body, apiKey });
    },

    /**
     * v2: start a deep crawl job.
     * @param {CrawlRequest} body
     * @param {string} [apiKey]
     * @returns {Promise<JobCreated>}
     */
    createCrawl(body, apiKey) {
        return request("/api/v2/scrapes", { method: "POST", body, apiKey });
    },

    /**
     * v2: poll a crawl job's status.
     * @param {string} jobId
     * @param {string} [apiKey]
     * @returns {Promise<JobStatus>}
     */
    getCrawl(jobId, apiKey) {
        return request(`/api/v2/scrapes/${jobId}`, { apiKey });
    },

    /**
     * v2: provision a tenant (returns its API key).
     * @param {string} name
     * @returns {Promise<TenantCreated>}
     */
    createTenant(name) {
        return request("/api/v2/tenants", { method: "POST", body: { name } });
    },

    /**
     * v2: download URL for a finished crawl.
     * @param {string} jobId
     * @param {"text" | "markdown" | "json" | "html" | "zip"} format
     * @returns {string}
     */
    exportUrl(jobId, format) {
        return `/api/v2/scrapes/${jobId}/export?format=${format}`;
    },
};
