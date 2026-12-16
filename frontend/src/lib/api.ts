import type { components } from "./schema";

export type HealthResponse = components["schemas"]["HealthResponse"];
export type CampaignSummary = components["schemas"]["CampaignSummary"];
export type CampaignListResponse = components["schemas"]["CampaignListResponse"];
export type CaseSummary = components["schemas"]["CaseSummary"];
export type CaseListResponse = components["schemas"]["CaseListResponse"];
export type CaseStatus = CaseSummary["status"];

export interface ListCasesParams {
  campaignId?: string;
  status?: CaseStatus;
  search?: string;
  limit?: number;
  offset?: number;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly url: string;

  constructor(status: number, detail: string, url: string) {
    super(`API ${status}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.url = url;
  }
}

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (!configured) {
    return "http://localhost:8000";
  }
  return configured.replace(/\/+$/, "");
}

async function requestJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const response = await fetch(url, {
    method: "GET",
    signal,
    cache: "no-store",
  });

  if (!response.ok) {
    let detail = response.statusText || "Request failed";
    try {
      const body = (await response.json()) as { detail?: unknown; message?: unknown };
      if (typeof body.detail === "string" && body.detail.trim()) {
        detail = body.detail;
      } else if (typeof body.message === "string" && body.message.trim()) {
        detail = body.message;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(response.status, detail, url);
  }

  return (await response.json()) as T;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health", signal);
}

export async function fetchCampaigns(signal?: AbortSignal): Promise<CampaignListResponse> {
  return requestJson<CampaignListResponse>("/api/v1/campaigns", signal);
}

export async function fetchCases(
  params: ListCasesParams = {},
  signal?: AbortSignal,
): Promise<CaseListResponse> {
  const query = new URLSearchParams();
  if (params.campaignId) {
    query.set("campaign_id", params.campaignId);
  }
  if (params.status) {
    query.set("status", params.status);
  }
  if (params.search && params.search.trim()) {
    query.set("search", params.search.trim());
  }
  if (typeof params.limit === "number") {
    query.set("limit", String(params.limit));
  }
  if (typeof params.offset === "number") {
    query.set("offset", String(params.offset));
  }

  const suffix = query.toString();
  const path = suffix ? `/api/v1/cases?${suffix}` : "/api/v1/cases";
  return requestJson<CaseListResponse>(path, signal);
}
