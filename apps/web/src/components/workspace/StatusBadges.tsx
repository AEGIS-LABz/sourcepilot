import { AlertTriangle, BadgeCheck, CircleHelp, Equal, ShieldX, Sparkles } from "lucide-react";
import type { ProductMatchResult, PurchasingPlan, QuotationLineAudit } from "@/types/procurement";

type MatchStatus = ProductMatchResult["match_status"] | "unknown";

export const matchMeta: Record<MatchStatus, { label: string; short: string; pill: string; icon: typeof BadgeCheck; rank: number }> = {
  exact_match: { label: "Exact match", short: "Exact", pill: "sp-pill--ok", icon: BadgeCheck, rank: 0 },
  spec_equivalent: { label: "Spec equivalent", short: "Equivalent", pill: "sp-pill--brand", icon: Equal, rank: 1 },
  potential_alternative: { label: "Alternative · needs approval", short: "Alternative", pill: "sp-pill--warn", icon: Sparkles, rank: 2 },
  insufficient_evidence: { label: "Insufficient evidence", short: "Unverified", pill: "sp-pill--warn", icon: CircleHelp, rank: 3 },
  incompatible: { label: "Hard rejected", short: "Rejected", pill: "sp-pill--danger", icon: ShieldX, rank: 4 },
  unknown: { label: "Not classified", short: "Unknown", pill: "sp-pill--neutral", icon: CircleHelp, rank: 5 },
};

export function MatchStatusBadge({ status, approved = false }: { status: MatchStatus; approved?: boolean }) {
  const meta = matchMeta[status] ?? matchMeta.unknown;
  const Icon = meta.icon;
  return <span className={`sp-pill ${approved ? "sp-pill--brand" : meta.pill}`}>
    <Icon className="h-3.5 w-3.5" aria-hidden="true" />{approved ? "Approved alternative" : meta.label}
  </span>;
}

const auditMeta: Record<QuotationLineAudit["audit_classification"], { label: string; pill: string }> = {
  verified_discrepancy: { label: "Arithmetic discrepancy", pill: "sp-pill--danger" },
  non_equivalent: { label: "Non-equivalent item", pill: "sp-pill--danger" },
  potential_savings: { label: "Potential savings", pill: "sp-pill--warn" },
  missing_info: { label: "Missing info", pill: "sp-pill--warn" },
  requires_clarification: { label: "Needs clarification", pill: "sp-pill--warn" },
  reasonable: { label: "Reasonable", pill: "sp-pill--ok" },
};

export function AuditBadge({ classification }: { classification: QuotationLineAudit["audit_classification"] }) {
  const meta = auditMeta[classification] ?? { label: String(classification).replaceAll("_", " "), pill: "sp-pill--neutral" };
  return <span className={`sp-pill ${meta.pill}`}>{meta.pill === "sp-pill--danger" ? <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" /> : <span className="sp-dot" aria-hidden="true" />}{meta.label}</span>;
}

export type Readiness = NonNullable<PurchasingPlan["decision_readiness"]>;
export const readinessMeta: Record<Readiness, { label: string; pill: string }> = {
  ready: { label: "Ready for review", pill: "sp-pill--ok" },
  needs_verification: { label: "Needs verification", pill: "sp-pill--warn" },
  over_budget: { label: "Over budget", pill: "sp-pill--danger" },
  incomplete: { label: "Missing items or plan", pill: "sp-pill--warn" },
};

export function ReadinessBadge({ readiness }: { readiness: Readiness }) {
  const meta = readinessMeta[readiness];
  return <span className={`sp-pill ${meta.pill}`}><span className="sp-dot" aria-hidden="true" />{meta.label}</span>;
}

export function StockBadge({ status }: { status: "in_stock" | "low_stock" | "out_of_stock" | "unknown" }) {
  const map = { in_stock: ["In stock", "sp-pill--ok"], low_stock: ["Low stock", "sp-pill--warn"], out_of_stock: ["Out of stock", "sp-pill--danger"], unknown: ["Unknown", "sp-pill--neutral"] } as const;
  const [label, pill] = map[status] ?? map.unknown;
  return <span className={`sp-pill ${pill}`}>{label}</span>;
}

export function formatAttr(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Unknown";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
