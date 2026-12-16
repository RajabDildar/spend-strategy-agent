import type { components } from "./schema";

export type HealthResponse = components["schemas"]["HealthResponse"];
export type CampaignSummary = components["schemas"]["CampaignSummary"];
export type CampaignListResponse = components["schemas"]["CampaignListResponse"];
export type CaseSummary = components["schemas"]["CaseSummary"];
export type CaseListResponse = components["schemas"]["CaseListResponse"];
export type CaseStatus = CaseSummary["status"];

export type CaseContextResponse = components["schemas"]["CaseContextResponse"];
export type PlacementMetricModel = components["schemas"]["PlacementMetricModel"];
export type ClientDeliveryModel = components["schemas"]["ClientDeliveryModel"];
export type PeerDeliveryModel = components["schemas"]["PeerDeliveryModel"];
export type AdModel = components["schemas"]["AdModel"];
export type AdLimitModel = components["schemas"]["AdLimitModel"];
export type ABTestModel = components["schemas"]["ABTestModel"];
export type VideoSegmentMetricModel = components["schemas"]["VideoSegmentMetricModel"];

export type TraceResponse = components["schemas"]["TraceResponse"];
export type VerifierAuditModel = components["schemas"]["VerifierAuditModel"];
export type CampaignPlan = components["schemas"]["CampaignPlan"];
export type AllocationItem = components["schemas"]["AllocationItem"];
export type DecisionMetricItem = components["schemas"]["DecisionMetricItem"];
export type CreativeRecommendationItem = components["schemas"]["CreativeRecommendationItem"];
export type ComparisonItem = components["schemas"]["ComparisonItem"];
export type EvidenceRefItem = components["schemas"]["EvidenceRefItem"];
export type PrimaryMetric = components["schemas"]["PrimaryMetric"];
export type SecondaryMetric = components["schemas"]["SecondaryMetric"];
export type MetricStatus = PrimaryMetric["status"];

export type AllocateRequest = components["schemas"]["AllocateRequest"];
export type AllocateUsageSummary = components["schemas"]["AllocateUsageSummary"];
export type MediaUploadResponse = components["schemas"]["MediaUploadResponse"];
export type CreativeInspectionResult = components["schemas"]["CreativeInspectionResult"];
export type TimestampedScene = components["schemas"]["TimestampedScene"];

export interface SSERunStartedPayload {
  run_id: string;
  case_id: string;
  as_of: string;
  budget_usd: number;
  timestamp: string;
}

export interface SSENodeCompletedPayload {
  node: string;
  duration_ms: number;
  summary: Record<string, unknown>;
}

export interface SSEToolCalledPayload {
  tool_name: string;
  args: Record<string, unknown>;
  cache_hit: boolean;
  result_preview: string;
}

export interface SSEVerifierResultPayload {
  passed: boolean;
  retry_count: number;
  errors: string[];
  warnings: string[];
  checks: Record<string, boolean>;
}

export interface SSERunCompletedPayload {
  run_id: string;
  case_id: string;
  plan: CampaignPlan;
  usage: AllocateUsageSummary;
  fallback_used: boolean;
  retries_used: number;
  verifier_result?: VerifierAuditModel | null;
}

export interface SSERunErrorPayload {
  error_code: string;
  message: string;
  run_id?: string | null;
  case_id?: string | null;
}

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
  readonly retryAfterSeconds: number | null;

  constructor(
    status: number,
    detail: string,
    url: string,
    retryAfterSeconds: number | null = null,
  ) {
    super(`API ${status}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.url = url;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (!configured) {
    return "http://localhost:8000";
  }
  return configured.replace(/\/+$/, "");
}

export function parseRetryAfterSeconds(response: Response): number | null {
  const raw = response.headers.get("retry-after");
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;

  const asInt = Number(trimmed);
  if (Number.isFinite(asInt) && asInt >= 0) {
    return Math.ceil(asInt);
  }
  const asDate = Date.parse(trimmed);
  if (!Number.isNaN(asDate)) {
    const diffSec = Math.ceil((asDate - Date.now()) / 1000);
    return diffSec > 0 ? diffSec : 1;
  }
  return null;
}

export async function extractErrorDetail(response: Response): Promise<string> {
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
  return detail;
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const response = await fetch(url, {
    method: "GET",
    cache: "no-store",
    ...init,
  });

  if (!response.ok) {
    const detail = await extractErrorDetail(response);
    const retryAfterSeconds = parseRetryAfterSeconds(response);
    throw new ApiError(response.status, detail, url, retryAfterSeconds);
  }

  return (await response.json()) as T;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health", { signal });
}

export async function fetchCampaigns(signal?: AbortSignal): Promise<CampaignListResponse> {
  return requestJson<CampaignListResponse>("/api/v1/campaigns", { signal });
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
  return requestJson<CaseListResponse>(path, { signal });
}

export async function fetchCaseContext(
  caseId: string,
  asOf?: string,
  signal?: AbortSignal,
): Promise<CaseContextResponse> {
  const encodedId = encodeURIComponent(caseId);
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  return requestJson<CaseContextResponse>(`/api/v1/cases/${encodedId}/context${query}`, {
    signal,
  });
}

export async function fetchTrace(
  caseId: string,
  signal?: AbortSignal,
): Promise<TraceResponse | null> {
  const url = `${getApiBaseUrl()}/api/v1/traces/${encodeURIComponent(caseId)}`;
  const response = await fetch(url, {
    method: "GET",
    signal,
    cache: "no-store",
  });

  if (response.status === 404) {
    return null;
  }
  if (!response.ok) {
    const detail = await extractErrorDetail(response);
    throw new ApiError(response.status, detail, url, parseRetryAfterSeconds(response));
  }
  return (await response.json()) as TraceResponse;
}

export function getMediaUrl(mediaPath: string): string {
  const trimmed = mediaPath.trim();
  if (!trimmed) return "";
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  if (trimmed.startsWith("/api/v1/media/")) {
    return `${getApiBaseUrl()}${trimmed}`;
  }
  const cleanRel = trimmed.replace(/^\/+/, "");
  const encodedPath = cleanRel
    .split("/")
    .filter(Boolean)
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  return `${getApiBaseUrl()}/api/v1/media/${encodedPath}`;
}

export async function uploadMediaCreative(
  formData: FormData,
  signal?: AbortSignal,
): Promise<MediaUploadResponse> {
  return requestJson<MediaUploadResponse>("/api/v1/media/upload", {
    method: "POST",
    body: formData,
    signal,
  });
}
