"""Core Pydantic v2 schemas for SourcePilot domain, API contracts, and telemetry."""

from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator


class OptimisationWeights(BaseModel):
    """Bounded objective coefficients; these never change landed-cost arithmetic."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    cost: float = Field(default=1, ge=0, le=100)
    suppliers: float = Field(default=15000, ge=0, le=1000000)
    evidence: float = Field(default=25000, ge=0, le=1000000)
    speed: float = Field(default=5000, ge=0, le=1000000)

    @model_validator(mode="after")
    def nonzero_objective(self):
        if not any(self.model_dump().values()):
            raise ValueError("At least one strategy priority must be positive")
        return self


class ActionDraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: Optional[str] = Field(default=None, min_length=1, max_length=400)
    body_markdown: Optional[str] = Field(default=None, min_length=1, max_length=50000)
    user_approved: Optional[bool] = None
    expected_revision: Optional[int] = Field(default=None, ge=1)


class ConstraintClass(str, Enum):
    HARD = "hard"
    SOFT = "soft"
    UNKNOWN_CLARIFICATION = "unknown_clarification"
    UNVERIFIABLE = "unverifiable"


class MatchStatus(str, Enum):
    EXACT_MATCH = "exact_match"
    SPEC_EQUIVALENT = "spec_equivalent"
    POTENTIAL_ALTERNATIVE = "potential_alternative"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INCOMPATIBLE = "incompatible"


class EvidenceStatus(str, Enum):
    CONFIRMED = "confirmed"
    CORROBORATED = "corroborated"
    CONFLICTING = "conflicting"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"
    OUTDATED = "outdated"
    USER_PROVIDED = "user_provided"


class StockStatus(str, Enum):
    IN_STOCK = "in_stock"
    LOW_STOCK = "low_stock"
    OUT_OF_STOCK = "out_of_stock"
    UNKNOWN = "unknown"


class QuoteAuditClass(str, Enum):
    VERIFIED_DISCREPANCY = "verified_discrepancy"
    POTENTIAL_SAVINGS = "potential_savings"
    MISSING_INFO = "missing_info"
    NON_EQUIVALENT = "non_equivalent"
    REASONABLE = "reasonable"
    REQUIRES_CLARIFICATION = "requires_clarification"


class StrategyName(str, Enum):
    CHEAPEST_COMPLETE = "cheapest_complete"
    SUPPLIER_CONSOLIDATION = "supplier_consolidation"
    VERIFIED_FIRST = "verified_first"
    FASTEST_VERIFIED = "fastest_verified"
    BALANCED_PARETO = "balanced_pareto"


class FieldEvidence(BaseModel):
    """Field-level provenance record."""

    id: Optional[str] = None
    field_name: Literal[
        "price",
        "stock",
        "specifications",
        "shipping",
        "gst",
        "warranty",
        "moq",
        "delivery_estimate",
        "supplier_identity",
    ]
    extracted_value: Optional[str] = None
    supporting_snippet: Optional[str] = None
    source_url: str
    source_domain: str
    extraction_method: Literal[
        "json_ld",
        "dom_selector",
        "markdown_llm",
        "serp_snippet",
        "policy_page",
        "amazon_api",
        "flipkart_api",
        "shopping_api",
        "user_provided",
        "demo_snapshot",
    ]
    verification_status: EvidenceStatus
    conflict_detail: Optional[str] = None
    retrieved_at: datetime


class RequirementSpec(BaseModel):
    """Structured procurement line-item requirement."""

    id: Optional[str] = None
    item_name: str
    brand: Optional[str] = None
    model_number: Optional[str] = None
    mpn: Optional[str] = None
    quantity: int = Field(gt=0, le=1000000)
    unit: str = "pcs"
    category: str = "electronics"
    hard_specs: Dict[str, Any] = Field(default_factory=dict)
    soft_prefs: Dict[str, Any] = Field(default_factory=dict)
    unknown_fields: List[str] = Field(default_factory=list)
    allow_equivalents: bool = True
    approved_alternative_ids: List[str] = Field(default_factory=list)


class ProjectConstraints(BaseModel):
    """Project-level hard and soft procurement constraints."""

    budget_paise: Optional[int] = Field(default=None, gt=0, le=1000000000000000000)
    max_suppliers: Optional[int] = Field(default=None, ge=1, le=20)
    delivery_pincode: Optional[str] = None
    delivery_deadline_days: Optional[int] = Field(default=None, ge=1, le=180)
    require_gst_invoice: bool = True
    claim_itc: bool = False
    allow_cost_saving_overbuy: bool = True
    approved_supplier_domains: List[str] = Field(default_factory=list)
    excluded_supplier_domains: List[str] = Field(default_factory=list)


class ExtractionDraftResponse(BaseModel):
    """Response from unstructured requirement extraction."""

    project_id: str
    title: str
    requirements: List[RequirementSpec]
    constraints: ProjectConstraints
    clarifications_needed: List[str] = Field(default_factory=list)
    extraction_method: str


class PriceTier(BaseModel):
    min_packs: int = Field(ge=1, le=1000000)
    max_packs: Optional[int] = Field(default=None, ge=1, le=1000000)
    unit_pack_price_paise: int = Field(ge=0, le=1000000000000)
    gross_unit_pack_price_paise: Optional[int] = Field(default=None, ge=0, le=2000000000000)
    net_unit_pack_price_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)

    @model_validator(mode="after")
    def valid_interval(self):
        if self.max_packs is not None and self.max_packs < self.min_packs:
            raise ValueError("Tier maximum must be at least its minimum")
        return self


class SupplierProfile(BaseModel):
    domain: str
    display_name: str
    supplier_type: Literal[
        "authorised_distributor", "marketplace", "independent", "unverified"
    ] = "independent"
    gst_invoice_supported: Optional[bool] = None
    base_shipping_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)
    free_shipping_threshold_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)
    mov_paise: int = Field(default=0, ge=0, le=1000000000000)
    shipping_policy_url: Optional[str] = None
    return_policy_url: Optional[str] = None
    contact_url: Optional[str] = None
    support_email: Optional[str] = None
    support_phone: Optional[str] = None
    city: Optional[str] = None


class NormalizedOffer(BaseModel):
    """Canonicalised supplier offer with explicit unknowns and evidence."""

    id: str
    requirement_id: str
    supplier_domain: str
    supplier_name: str
    supplier_type: str = "independent"
    offer_url: str
    seller_name: Optional[str] = None
    supplier_sku: Optional[str] = None
    raw_title: str
    extracted_mpn: Optional[str] = None
    extracted_specs: Dict[str, Any] = Field(default_factory=dict)
    pack_size: int = Field(default=1, ge=1, le=1000000)
    quantity_unit: Optional[str] = None
    quantity_error: Optional[str] = None
    source_pack_size: Optional[int] = Field(default=None, ge=1, le=1000000)
    moq_packs: int = Field(default=1, ge=1, le=1000000)
    unit_pack_price_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)
    tax_inclusive: Optional[bool] = None
    gst_rate_bps: Optional[int] = Field(default=1800, ge=0, le=10000)
    gross_unit_pack_price_paise: Optional[int] = Field(default=None, ge=0, le=2000000000000)
    net_unit_pack_price_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)
    available_stock_packs: Optional[int] = Field(default=None, ge=0, le=1000000)
    stock_status: StockStatus = StockStatus.UNKNOWN
    estimated_delivery_days: Optional[int] = Field(default=None, ge=0, le=3650)
    price_tiers: List[PriceTier] = Field(default_factory=list)
    pricing_normalisation_version: int = 0
    pricing_requires_refresh: bool = False
    base_shipping_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)
    free_shipping_threshold_paise: Optional[int] = Field(default=None, ge=0, le=1000000000000)
    mov_paise: int = Field(default=0, ge=0, le=1000000000000)
    gst_invoice_supported: Optional[bool] = None
    supplier_email: Optional[str] = None
    supplier_phone: Optional[str] = None
    supplier_rating: Optional[float] = Field(default=None, ge=0.0, le=5.0)
    supplier_reviews_count: Optional[int] = Field(default=None, ge=0)
    contact_url: Optional[str] = None
    policy_url: Optional[str] = None
    is_demo_cached: bool = False
    retrieved_at: datetime
    evidence: List[FieldEvidence] = Field(default_factory=list)


class AttributeCheck(BaseModel):
    attr: str
    required: Any
    found: Any
    severity: Literal["hard", "soft"] = "hard"


class ProductMatchResult(BaseModel):
    offer_id: str
    requirement_id: str
    match_status: MatchStatus
    matching_attributes: List[AttributeCheck] = Field(default_factory=list)
    conflicting_attributes: List[AttributeCheck] = Field(default_factory=list)
    missing_attributes: List[str] = Field(default_factory=list)
    decision_reason: str
    user_override_approved: bool = False
    user_dismissed: bool = False


class QuotationLineAudit(BaseModel):
    line_no: int
    raw_description: str
    extracted_mpn: Optional[str] = None
    quantity: int
    pack_size: int = 1
    quoted_unit_price_paise: int
    tax_rate_bps: Optional[int] = None
    tax_inclusive: Optional[bool] = None
    declared_line_total_paise: Optional[int] = None
    computed_line_total_paise: int
    market_benchmark_paise: Optional[int] = None
    market_benchmark_url: Optional[str] = None
    audit_classification: QuoteAuditClass
    audit_notes: str


class QuotationAuditReport(BaseModel):
    quotation_id: str
    project_id: str
    supplier_name_raw: Optional[str] = None
    quote_number: Optional[str] = None
    quote_date: Optional[date] = None
    valid_until: Optional[date] = None
    declared_subtotal_paise: Optional[int] = None
    computed_subtotal_paise: int
    declared_tax_paise: Optional[int] = None
    computed_tax_paise: int
    declared_shipping_paise: Optional[int] = None
    declared_total_paise: Optional[int] = None
    computed_total_paise: int
    arithmetic_discrepancy_paise: int
    duplicate_lines: List[str] = Field(default_factory=list)
    missing_spec_lines: List[int] = Field(default_factory=list)
    payment_terms: Optional[str] = None
    warranty_terms: Optional[str] = None
    delivery_terms: Optional[str] = None
    lines: List[QuotationLineAudit]
    redacted_before_llm: bool = True


class PlanLineAllocation(BaseModel):
    requirement_id: str
    item_name: str
    required_quantity: int
    required_unit: str = "pcs"
    offer_id: str
    supplier_domain: str
    supplier_name: str
    offer_title: str
    offer_url: str
    packs_to_buy: int
    pack_size: int
    units_received: int
    excess_units: int
    effective_pack_price_paise: int
    line_subtotal_paise: int
    excess_waste_paise: int
    evidence_warnings: List[str] = Field(default_factory=list)


class SupplierOrderSummary(BaseModel):
    supplier_domain: str
    supplier_name: str
    items_subtotal_paise: int
    shipping_paise: Optional[int] = None
    shipping_unknown: bool = False
    supplier_total_paise: int
    item_count: int


class PurchasingPlan(BaseModel):
    id: str
    strategy_name: StrategyName
    label: str
    is_recommended: bool = False
    is_partial: bool = False
    decision_readiness: Literal["ready", "needs_verification", "over_budget", "incomplete"] = "needs_verification"
    relaxed_constraints: List[str] = Field(default_factory=list)
    budget_shortfall_paise: int = Field(default=0, ge=0)
    evidence_confirmed_fields: int = Field(default=0, ge=0)
    evidence_required_fields: int = Field(default=0, ge=0)
    uncovered_requirement_ids: List[str] = Field(default_factory=list)
    total_known_cost_paise: int
    total_items_cost_paise: int
    total_shipping_paise: int
    excess_pack_waste_paise: int
    supplier_count: int
    max_verified_delivery_days: Optional[int] = None
    evidence_confirmed_ratio: str
    unverified_charge_flags: List[str] = Field(default_factory=list)
    line_items: List[PlanLineAllocation]
    supplier_summaries: List[SupplierOrderSummary]
    explanation_summary: str


class OptimisationResponse(BaseModel):
    quantity_normalisation_version: int = 0
    optimisation_run_id: str
    project_id: str
    solver_status: Literal["optimal", "feasible", "infeasible", "partial", "timeout"]
    duration_ms: int
    applied_weights: Optional[OptimisationWeights] = None
    naive_baseline_paise: Optional[int] = None
    naive_baseline_details: Optional[Dict[str, Any]] = None
    plans: List[PurchasingPlan]
    infeasibility_diagnosis: Optional[Dict[str, Any]] = None


class RescuePerturbation(BaseModel):
    disabled_suppliers: List[str] = Field(default_factory=list)
    out_of_stock_offers: List[str] = Field(default_factory=list)
    price_multipliers: Dict[str, float] = Field(default_factory=dict)  # domain or offer_id -> factor
    new_budget_paise: Optional[int] = None
    new_max_suppliers: Optional[int] = None
    quantity_overrides: Dict[str, int] = Field(default_factory=dict)
    rejected_alternative_offer_ids: List[str] = Field(default_factory=list)
    new_deadline_days: Optional[int] = None


class RescueResponse(BaseModel):
    scenario_id: str
    baseline_plan: Optional[PurchasingPlan] = None
    revised_optimisation: OptimisationResponse
    cost_delta_paise: Optional[int] = None
    switched_items: List[Dict[str, Any]] = Field(default_factory=list)
    change_summary: str
    delta_credits_used: int = 0


class ActionDraftResponse(BaseModel):
    id: str
    draft_type: Literal[
        "rfq", "negotiation_email", "clarification", "po_draft", "approval_summary"
    ]
    supplier_domain: Optional[str] = None
    subject: str
    body_markdown: str
    cited_urls: List[str] = Field(default_factory=list)
    user_approved: bool = False
    plan_id: Optional[str] = None
    input_revision: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    revision: int = Field(default=1, ge=1)


class ScrapingdogTelemetrySummary(BaseModel):
    account_credits_remaining: Optional[int] = None
    account_concurrency_limit: Optional[int] = None
    account_status_note: str = "Not queried"
    requests_made: int
    successful_requests: int
    failed_requests: int
    cache_hits: int
    credits_consumed: int
    credit_accounting_note: str
    by_endpoint: Dict[str, int]
    sources_discovered: int
    offers_extracted: int
    duplicates_removed: int
    incompatible_rejected: int
    evidence_coverage_pct: float
    research_duration_ms: int
    optimisation_duration_ms: int
    logs: List[Dict[str, Any]] = Field(default_factory=list)
