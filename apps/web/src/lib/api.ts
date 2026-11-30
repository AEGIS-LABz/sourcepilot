import type {
  ActionDraft,
  OptimisationWeights,
  OptimisationResponse,
  ProjectConstraints,
  ProjectDetail,
  ProjectSummary,
  PurchasingPlan,
  RequirementSpec,
  RescueResponse,
} from "@/types/procurement";

// Same-origin gateway keeps bearer tokens out of download links and SSE URLs.
export const API_BASE = "/api/procurement";

export function hasUnknownShipping(plan: PurchasingPlan): boolean {
  return plan.supplier_summaries.some(s => s.shipping_unknown) || plan.unverified_charge_flags.some(w => /shipping.*(?:missing|unconfirmed|unknown)/i.test(w));
}

export function isRecommendedPlan(plan: PurchasingPlan): boolean {
  return plan.is_recommended && !plan.is_partial && plan.decision_readiness !== "over_budget" && plan.decision_readiness !== "incomplete";
}

export function formatINR(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "Unknown";
  const inr = paise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(inr);
}

export function evidenceCoverage(ratio: string | undefined): number | null {
  if (!ratio) return null;
  const [confirmed, total] = ratio.split("/").map(Number);
  return Number.isFinite(confirmed) && Number.isFinite(total) && total > 0
    ? Math.max(0, Math.min(100, confirmed / total * 100)) : null;
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined") {
      const login = new URL("/login", window.location.origin);
      login.searchParams.set("next", window.location.pathname + window.location.search);
      window.location.assign(login.href);
    }
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = typeof err.detail === "string" ? err.detail : err.detail ? JSON.stringify(err.detail) : err.message || msg;
    } catch {
      // ignore non-json
    }
    const reference = res.headers.get("x-request-id");
    throw new Error(reference ? `${msg} (reference ${reference})` : msg);
  }
  return res.json() as Promise<T>;
}

export async function getHealth(): Promise<{
  status: string;
  scrapingdog_configured: boolean;
  llm_configured: boolean;
  llm_model: string;
}> {
  const res = await fetch(`${API_BASE}/api/v1/health`, { cache: "no-store" });
  return handleJson(res);
}

export async function listProjects(): Promise<{ projects: ProjectSummary[] }> {
  const res = await fetch(`${API_BASE}/api/v1/projects`, { cache: "no-store" });
  return handleJson(res);
}

export async function getProject(id: string): Promise<ProjectDetail> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${id}`, { cache: "no-store" });
  return handleJson(res);
}

export async function loadDemoBenchmark(): Promise<{
  project_id: string;
  title: string;
  is_demo_cached: boolean;
}> {
  const res = await fetch(`${API_BASE}/api/v1/projects/load-demo?include_quotation=true`, {
    method: "POST",
  });
  return handleJson(res);
}

export async function extractRequirements(formData: FormData): Promise<{
  project_id: string;
  title: string;
}> {
  const res = await fetch(`${API_BASE}/api/v1/projects/extract-requirements`, {
    method: "POST",
    body: formData,
  });
  return handleJson(res);
}

export async function auditQuotation(formData: FormData): Promise<{
  project_id: string;
  quotation_id: string;
}> {
  const res = await fetch(`${API_BASE}/api/v1/quotations/audit`, {
    method: "POST",
    body: formData,
  });
  return handleJson(res);
}

export async function updateRequirements(
  projectId: string,
  requirements: RequirementSpec[],
  constraints: ProjectConstraints,
  expectedRevision?: string
): Promise<{ project_id: string; estimated_credits: number }> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/requirements`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      requirements,
      constraints,
      expected_revision: expectedRevision,
      confirm_for_research: true,
    }),
  });
  return handleJson(res);
}

export async function startLiveResearch(
  projectId: string,
  creditBudget?: number,
  depth: "standard" | "deep_market_scan" = "standard"
): Promise<{ research_run_id: string; stream_url: string }> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      credit_budget: creditBudget ?? null,
      use_demo_fallback_if_unconfigured: false,
      depth,
    }),
  });
  return handleJson(res);
}

export interface PlanProofItem {
  offer_id: string;
  item_name: string;
  supplier_name: string;
  source_url: string;
  image_data_url: string;
  captured_at: string;
}

export async function capturePlanProofPack(
  projectId: string,
  planId: string
): Promise<{
  plan_id: string;
  credits_consumed: number;
  proofs: PlanProofItem[];
  failed: Array<{ offer_id: string; source_url: string; reason: string }>;
}> {
  return handleJson(
    await fetch(`${API_BASE}/api/v1/projects/${projectId}/plans/${planId}/screenshots`, {
      method: "POST",
      headers: { "X-SourcePilot-Credit-Consent": "true" },
    })
  );
}

export interface ResearchRunStatus { id: string; project_id: string; status: string; error?: string | null }
export async function getLatestResearch(projectId: string): Promise<{ run: ResearchRunStatus | null }> {
  return handleJson(await fetch(`${API_BASE}/api/v1/projects/${projectId}/research/latest`, { cache: "no-store" }));
}
export async function cancelResearch(runId: string): Promise<{ status: string }> {
  return handleJson(await fetch(`${API_BASE}/api/v1/research/${encodeURIComponent(runId)}/cancel`, { method: "POST" }));
}

export async function runOptimise(
  projectId: string,
  weights?: OptimisationWeights,
  signal?: AbortSignal,
  expectedRevision?: string
): Promise<OptimisationResponse> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/optimise`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ weights, allow_partial: true, expected_revision: expectedRevision }),
    signal,
  });
  return handleJson(res);
}

export async function updateActionDraft(projectId: string, draftId: string, update: Partial<Pick<ActionDraft, "subject" | "body_markdown" | "user_approved">> & { expected_revision?: number }): Promise<ActionDraft> {
  return handleJson(await fetch(`${API_BASE}/api/v1/projects/${projectId}/actions/${draftId}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(update),
  }));
}

export async function captureScreenshot(projectId: string, offerId: string): Promise<Blob> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/offers/${offerId}/screenshot`, { method: "POST" });
  if (!res.ok) await handleJson(res);
  return res.blob();
}

export interface LocalSupplier {
  title: string | null;
  address: string | null;
  phone: string | null;
  website: string | null;
  rating: number | null;
  reviews_count?: number | null;
  place_id: string | null;
  data_id?: string | null;
}
export async function findLocalSuppliers(query: string): Promise<{ suppliers: LocalSupplier[]; credits_consumed: number }> {
  return handleJson(await fetch(`${API_BASE}/api/v1/suppliers/local?query=${encodeURIComponent(query)}`, { cache: "no-store", headers: { "X-SourcePilot-Credit-Consent": "true" } }));
}

export interface LocalSupplierDetails {
  credits_consumed: number;
  place: Record<string, unknown>;
  reviews: Array<{ author: string; rating: number | null; date: string | null; snippet: string }>;
}

export async function getLocalSupplierDetails(params: {
  data_id?: string | null;
  place_id?: string | null;
  include_reviews?: boolean;
}): Promise<LocalSupplierDetails> {
  const qs = new URLSearchParams();
  if (params.data_id) qs.set("data_id", params.data_id);
  if (params.place_id) qs.set("place_id", params.place_id);
  qs.set("include_reviews", String(params.include_reviews ?? true));
  return handleJson(
    await fetch(`${API_BASE}/api/v1/suppliers/local/details?${qs.toString()}`, {
      cache: "no-store",
      headers: { "X-SourcePilot-Credit-Consent": "true" },
    })
  );
}

export interface SupplierTrustReport {
  found: boolean;
  query: string;
  credits_consumed: number;
  place: {
    title?: string | null;
    address?: string | null;
    phone?: string | null;
    website?: string | null;
    rating?: number | null;
    reviews_count?: number | null;
    type?: string | null;
    open_state?: string | null;
    hours?: unknown;
    place_id?: string | null;
    data_id?: string | null;
  } | null;
  reviews: Array<{ author: string; rating: number | null; date: string | null; snippet: string }>;
}

export async function verifySupplierTrust(params: {
  supplier_name: string;
  supplier_domain?: string | null;
  city?: string | null;
}): Promise<SupplierTrustReport> {
  return handleJson(
    await fetch(`${API_BASE}/api/v1/suppliers/trust`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-SourcePilot-Credit-Consent": "true",
      },
      body: JSON.stringify(params),
    })
  );
}

export async function getDemoComparison(): Promise<{ is_demo_cached: boolean; optimisation: OptimisationResponse }> {
  return handleJson(await fetch(`${API_BASE}/api/v1/benchmarks/demo`, { cache: "no-store" }));
}

export async function overrideOfferMatch(
  projectId: string,
  offerId: string,
  approvedOrOpts: boolean | { approved?: boolean; dismissed?: boolean; reason?: string; expected_revision?: string },
  reason?: string
): Promise<{ input_revision: string; optimisation: OptimisationResponse }> {
  const payload =
    typeof approvedOrOpts === "boolean"
      ? { approved: approvedOrOpts, reason: reason ?? "Approved by buyer" }
      : {
          ...(approvedOrOpts.approved !== undefined ? { approved: approvedOrOpts.approved } : {}),
          ...(approvedOrOpts.dismissed !== undefined ? { dismissed: approvedOrOpts.dismissed } : {}),
          reason: approvedOrOpts.reason ?? reason ?? "Updated by buyer",
          expected_revision: approvedOrOpts.expected_revision,
        };
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/offers/${offerId}/override`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson(res);
}

export async function runRescueSimulation(
  projectId: string,
  perturbations: {
    disabled_suppliers: string[];
    new_budget_paise?: number | null;
    new_max_suppliers?: number | null;
    price_multipliers?: Record<string, number>;
  }
): Promise<RescueResponse> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/rescue`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(perturbations),
  });
  return handleJson(res);
}

export async function generateActionDraft(
  projectId: string,
  draftType: string,
  supplierDomain?: string | null,
  planId?: string | null
): Promise<ActionDraft> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/actions/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      draft_type: draftType,
      supplier_domain: supplierDomain ?? null,
      plan_id: planId ?? null,
    }),
  });
  return handleJson(res);
}

export interface IntegrationSettings {
  app_env: string;
  auth_mode: string;
  allow_local_key_update: boolean;
  scrapingdog_configured: boolean;
  scrapingdog_key_hint: string | null;
  scrapingdog_run_credit_budget: number;
  scrapingdog_daily_credit_budget: number;
  llm_configured: boolean;
  llm_key_hint: string | null;
  llm_model: string;
}

export async function getIntegrationSettings(): Promise<IntegrationSettings> {
  return handleJson(await fetch(`${API_BASE}/api/v1/settings/integrations`, { cache: "no-store" }));
}

export async function updateIntegrationSettings(payload: {
  scrapingdog_api_key?: string;
  clear_scrapingdog_key?: boolean;
  gemini_api_key?: string;
  clear_gemini_key?: boolean;
  gemini_model?: string;
  scrapingdog_run_credit_budget?: number;
  scrapingdog_daily_credit_budget?: number;
}): Promise<IntegrationSettings> {
  const res = await fetch(`${API_BASE}/api/v1/settings/integrations`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson(res);
}

export async function testScrapingdogIntegration(): Promise<{
  ok: boolean;
  account: {
    credits_remaining: number | null;
    concurrency_limit: number | null;
    request_limit?: number | null;
    request_used?: number | null;
    pack?: string | null;
    validity_days?: number | null;
    note: string;
  };
}> {
  const res = await fetch(`${API_BASE}/api/v1/settings/integrations/test`, { method: "POST" });
  return handleJson(res);
}

export async function testGeminiIntegration(): Promise<{
  ok: boolean;
  model_available: boolean;
  model: string;
  suggested_models: string[];
  note: string;
}> {
  const res = await fetch(`${API_BASE}/api/v1/settings/integrations/test-gemini`, { method: "POST" });
  return handleJson(res);
}
