export interface FieldEvidence {
  id?: string | null;
  field_name:
    | "price"
    | "stock"
    | "specifications"
    | "shipping"
    | "gst"
    | "warranty"
    | "moq"
    | "delivery_estimate"
    | "supplier_identity";
  extracted_value: string | null;
  supporting_snippet: string | null;
  source_url: string;
  source_domain: string;
  extraction_method: string;
  verification_status:
    | "confirmed"
    | "corroborated"
    | "conflicting"
    | "estimated"
    | "unknown"
    | "outdated"
    | "user_provided";
  conflict_detail?: string | null;
  retrieved_at: string;
}

export interface RequirementSpec {
  id?: string;
  item_name: string;
  brand?: string | null;
  model_number?: string | null;
  mpn?: string | null;
  quantity: number;
  unit: string;
  category: string;
  hard_specs: Record<string, unknown>;
  soft_prefs: Record<string, unknown>;
  unknown_fields: string[];
  allow_equivalents: boolean;
  approved_alternative_ids: string[];
}

export interface ProjectConstraints {
  budget_paise: number | null;
  max_suppliers: number | null;
  delivery_pincode: string | null;
  delivery_deadline_days: number | null;
  require_gst_invoice: boolean;
  claim_itc: boolean;
  approved_supplier_domains: string[];
  excluded_supplier_domains: string[];
}

export interface NormalizedOffer {
  id: string;
  requirement_id: string;
  supplier_domain: string;
  supplier_name: string;
  supplier_type: string;
  offer_url: string;
  seller_name?: string | null;
  supplier_sku?: string | null;
  raw_title: string;
  extracted_mpn?: string | null;
  extracted_specs: Record<string, unknown>;
  pack_size: number;
  moq_packs: number;
  unit_pack_price_paise: number | null;
  tax_inclusive: boolean | null;
  gst_rate_bps: number | null;
  gross_unit_pack_price_paise: number | null;
  net_unit_pack_price_paise: number | null;
  available_stock_packs: number | null;
  stock_status: "in_stock" | "low_stock" | "out_of_stock" | "unknown";
  estimated_delivery_days: number | null;
  base_shipping_paise: number | null;
  free_shipping_threshold_paise: number | null;
  mov_paise: number;
  gst_invoice_supported: boolean | null;
  supplier_email?: string | null;
  supplier_phone?: string | null;
  supplier_rating?: number | null;
  supplier_reviews_count?: number | null;
  contact_url?: string | null;
  policy_url?: string | null;
  is_demo_cached: boolean;
  retrieved_at: string;
  evidence: FieldEvidence[];
}

export interface AttributeCheck {
  attr: string;
  required: unknown;
  found: unknown;
  severity: "hard" | "soft";
}

export interface ProductMatchResult {
  offer_id: string;
  requirement_id: string;
  match_status:
    | "exact_match"
    | "spec_equivalent"
    | "potential_alternative"
    | "insufficient_evidence"
    | "incompatible";
  matching_attributes: AttributeCheck[];
  conflicting_attributes: AttributeCheck[];
  missing_attributes: string[];
  decision_reason: string;
  user_override_approved: boolean;
  user_dismissed?: boolean;
}

export interface PlanLineAllocation {
  requirement_id: string;
  item_name: string;
  required_quantity: number;
  required_unit?: string;
  offer_id: string;
  supplier_domain: string;
  supplier_name: string;
  offer_title: string;
  offer_url: string;
  packs_to_buy: number;
  pack_size: number;
  units_received: number;
  excess_units: number;
  effective_pack_price_paise: number;
  line_subtotal_paise: number;
  excess_waste_paise: number;
  evidence_warnings: string[];
}

export interface SupplierOrderSummary {
  supplier_domain: string;
  supplier_name: string;
  items_subtotal_paise: number;
  shipping_paise: number | null;
  shipping_unknown: boolean;
  supplier_total_paise: number;
  item_count: number;
}

export interface PurchasingPlan {
  id: string;
  strategy_name: string;
  label: string;
  is_recommended: boolean;
  is_partial: boolean;
  decision_readiness?: "ready" | "needs_verification" | "over_budget" | "incomplete";
  relaxed_constraints?: string[];
  budget_shortfall_paise?: number;
  evidence_confirmed_fields?: number;
  evidence_required_fields?: number;
  uncovered_requirement_ids: string[];
  total_known_cost_paise: number;
  total_items_cost_paise: number;
  total_shipping_paise: number;
  excess_pack_waste_paise: number;
  supplier_count: number;
  max_verified_delivery_days: number | null;
  evidence_confirmed_ratio: string;
  unverified_charge_flags: string[];
  line_items: PlanLineAllocation[];
  supplier_summaries: SupplierOrderSummary[];
  explanation_summary: string;
}

export interface OptimisationResponse {
  optimisation_run_id: string;
  project_id: string;
  solver_status: "optimal" | "feasible" | "infeasible" | "partial" | "timeout";
  duration_ms: number;
  applied_weights?: OptimisationWeights | null;
  naive_baseline_paise: number | null;
  naive_baseline_details?: {
    total_paise: number;
    items_paise: number;
    shipping_paise: number;
    shipping_unknown?: boolean;
    supplier_count: number;
  } | null;
  plans: PurchasingPlan[];
  infeasibility_diagnosis?: {
    reasons: string[];
    suggested_relaxations: string[];
  } | null;
}

export interface OptimisationWeights { cost: number; suppliers: number; evidence: number; speed: number }

export interface QuotationLineAudit {
  line_no: number;
  raw_description: string;
  extracted_mpn?: string | null;
  quantity: number;
  pack_size: number;
  quoted_unit_price_paise: number;
  tax_rate_bps?: number | null;
  tax_inclusive?: boolean | null;
  declared_line_total_paise?: number | null;
  computed_line_total_paise: number;
  market_benchmark_paise?: number | null;
  market_benchmark_url?: string | null;
  audit_classification:
    | "verified_discrepancy"
    | "potential_savings"
    | "missing_info"
    | "non_equivalent"
    | "reasonable"
    | "requires_clarification";
  audit_notes: string;
}

export interface QuotationAuditReport {
  quotation_id: string;
  project_id: string;
  supplier_name_raw?: string | null;
  quote_number?: string | null;
  declared_subtotal_paise?: number | null;
  computed_subtotal_paise: number;
  declared_tax_paise?: number | null;
  computed_tax_paise: number;
  declared_shipping_paise?: number | null;
  declared_total_paise?: number | null;
  computed_total_paise: number;
  arithmetic_discrepancy_paise: number;
  duplicate_lines: string[];
  missing_spec_lines: number[];
  payment_terms?: string | null;
  warranty_terms?: string | null;
  delivery_terms?: string | null;
  lines: QuotationLineAudit[];
  redacted_before_llm: boolean;
}

export interface ScrapingdogTelemetrySummary {
  account_credits_remaining: number | null;
  account_concurrency_limit: number | null;
  account_status_note: string;
  requests_made: number;
  successful_requests: number;
  failed_requests: number;
  cache_hits: number;
  credits_consumed: number;
  credit_accounting_note: string;
  by_endpoint: Record<string, number>;
  sources_discovered: number;
  offers_extracted: number;
  duplicates_removed: number;
  incompatible_rejected: number;
  evidence_coverage_pct: number;
  research_duration_ms: number;
  optimisation_duration_ms: number;
  logs: Array<{
    endpoint: string;
    target: string;
    http_status: number | null;
    success: boolean;
    cache_hit: boolean;
    credits_charged: number;
    latency_ms: number;
    error?: string | null;
  }>;
}

export interface ActionDraft {
  id: string;
  draft_type: string;
  supplier_domain?: string | null;
  subject: string;
  body_markdown: string;
  cited_urls: string[];
  user_approved: boolean;
  plan_id?: string | null;
  input_revision?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  revision?: number;
}

export interface RescueResponse {
  scenario_id: string;
  baseline_plan: PurchasingPlan | null;
  revised_optimisation: OptimisationResponse;
  cost_delta_paise: number | null;
  switched_items: Array<{
    item_name: string;
    previous_supplier: string;
    new_supplier: string;
    previous_cost_paise: number;
    new_cost_paise: number;
    reason: string;
  }>;
  change_summary: string;
  delta_credits_used: number;
}

export interface ProjectDetail {
  id: string;
  role?: "owner" | "buyer" | "reviewer" | "approver";
  input_revision?: string;
  title: string;
  source_type: string;
  status: string;
  requirements: RequirementSpec[];
  constraints: ProjectConstraints;
  clarifications: string[];
  offers_by_req: Record<string, NormalizedOffer[]>;
  matches_by_offer: Record<string, ProductMatchResult>;
  quotation: QuotationAuditReport | null;
  telemetry: ScrapingdogTelemetrySummary | null;
  optimisation: OptimisationResponse | null;
  action_drafts: ActionDraft[];
}

export interface ProjectSummary {
  id: string;
  title: string;
  source_type: string;
  status: string;
  item_count: number;
  budget_paise: number | null;
  best_cost_paise: number | null;
  naive_baseline_paise: number | null;
  supplier_count: number | null;
  updated_at: string;
}
