// GENERATED FILE - do not edit by hand.
// Regenerate with: python scripts/generate_types.py
// Source of truth: the Pydantic models behind Unified Scraper API.

export interface CrawlRequest {
  url: string;
  max_depth?: number;
  max_pages?: number;
}

export interface FieldDefinition {
  name: string;
  description: string;
  type?: string;
}

export interface HTTPValidationError {
  detail?: Array<ValidationError>;
}

export interface JobCreated {
  job_id: string;
  status: string;
}

export interface JobStatus {
  job_id: string;
  url: string;
  kind: string;
  status: string;
  pages_crawled: number;
  formats: Array<string>;
  error?: null | string;
  created_at: string;
  completed_at?: null | string;
}

export interface ScrapeRequest {
  url: string;
  fields: Array<FieldDefinition>;
  instruction?: string;
}

export interface TenantCreateRequest {
  name: string;
}

export interface TenantCreated {
  tenant_id: string;
  name: string;
  api_key: string;
}

export interface ValidationError {
  loc: Array<number | string>;
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}
