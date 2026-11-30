"use client";
import type { FieldEvidence, NormalizedOffer, PlanLineAllocation, ProductMatchResult, ProjectDetail, PurchasingPlan, RequirementSpec } from "@/types/procurement";

const gateFill: Record<string, [string, string]> = {
  exact_match: ["#ecfdf5", "#6ee7b7"],
  spec_equivalent: ["#f0fdfa", "#5eead4"],
  potential_alternative: ["#fffbeb", "#fcd34d"],
  insufficient_evidence: ["#fffbeb", "#fcd34d"],
  incompatible: ["#fef2f2", "#fca5a5"],
};
const verified = (status: FieldEvidence["verification_status"]) => status === "confirmed" || status === "corroborated";
const chipColors = (status: FieldEvidence["verification_status"]): [string, string] =>
  verified(status) ? ["#e5eecf", "#1b2923"] : status === "conflicting" ? ["#fee2e2", "#7f1d1d"] : ["#fef3c7", "#78350f"];

export function EvidenceGraph({ project, plan, onSelect }: {
  project: ProjectDetail; plan: PurchasingPlan | null;
  onSelect: (offer: NormalizedOffer, match: ProductMatchResult | null, field?: FieldEvidence["field_name"]) => void;
}) {
  const rows = project.requirements.flatMap<{ req: RequirementSpec; allocation: PlanLineAllocation | undefined }>(req => {
    const allocations = plan?.line_items.filter(line => line.requirement_id === req.id) ?? [];
    return allocations.length ? allocations.map(allocation => ({ req, allocation })) : [{ req, allocation: undefined }];
  });
  return <section className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="font-bold">Decision evidence graph</h2><p className="mt-1 text-xs text-slate-500">Selected plan · follow a requirement through its match gate to each source field. Activate a node to inspect provenance.</p></div>
      <ul className="flex flex-wrap gap-1.5 text-xs" aria-label="Legend">
        <li className="sp-pill sp-pill--ok">Confirmed field</li><li className="sp-pill sp-pill--warn">Unverified field</li><li className="sp-pill sp-pill--danger">Conflict / rejected</li>
      </ul>
    </div>
    <div className="mt-4 grid gap-3 lg:hidden">{rows.map(({ req, allocation }) => {
      const offer = (project.offers_by_req[req.id ?? ""] ?? []).find(candidate => candidate.id === allocation?.offer_id);
      return <article key={`${req.id}-${allocation?.offer_id}`} className="rounded-lg border border-slate-200 p-3"><h3 className="text-sm font-semibold">{req.item_name}</h3><p className="mt-1 text-xs text-slate-600">{offer?.supplier_name ?? "No selected offer"}{offer && project.matches_by_offer[offer.id] ? ` · ${project.matches_by_offer[offer.id].match_status.replaceAll("_", " ")}` : ""}</p><div className="mt-2 flex flex-wrap gap-2">{offer?.evidence.map((ev, i) => <button key={i} type="button" className={`sp-button sp-button--sm ${verified(ev.verification_status) ? "border-teal-200 bg-teal-50 text-teal-900" : ev.verification_status === "conflicting" ? "border-red-200 bg-red-50 text-red-900" : "border-amber-200 bg-amber-50 text-amber-900"}`} onClick={() => onSelect(offer, project.matches_by_offer[offer.id] ?? null, ev.field_name)}>{ev.field_name.replaceAll("_", " ")} · {ev.verification_status}</button>)}{!offer?.evidence.length && <span className="text-xs text-amber-900">No field evidence available</span>}</div></article>;
    })}</div>
    <div role="region" aria-label="Evidence graph" tabIndex={0} className="mt-4 hidden overflow-x-auto lg:block">
      <svg viewBox={`0 0 1080 ${Math.max(180, rows.length * 180 + 40)}`} className="min-w-[900px] w-full" aria-labelledby="graph-title">
        <title id="graph-title">Requirement to product match gate to selected supplier offer to field evidence</title>
        <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#94a3b8" /></marker></defs>
        {["Requirement", "Product match gate", "Selected supplier offer", "Field-level evidence"].map((label, i) => <text key={label} x={[8, 290, 530, 820][i]} y={16} fontSize={12} fill="#64748b">{label}</text>)}
        {rows.map(({ req, allocation }, row) => {
          const offer = (project.offers_by_req[req.id ?? ""] ?? []).find(o => o.id === allocation?.offer_id);
          const match = offer ? project.matches_by_offer[offer.id] ?? null : null;
          const y = 36 + row * 180;
          const nodes = [
            { x: 8, width: 248, title: req.item_name, detail: `Quantity ${req.quantity}` },
            { x: 290, width: 205, title: match?.match_status.replaceAll("_", " ") ?? "Awaiting match", detail: match?.user_override_approved ? "Buyer approved alternative" : "Deterministic specification gate" },
            { x: 530, width: 250, title: offer?.supplier_name ?? "No selected offer", detail: offer?.raw_title ?? "Run research and solve a plan" },
          ];
          return <g key={`${req.id}-${allocation?.offer_id ?? "uncovered"}`}>
            {[256, 495, 780].map(x => <path key={x} d={`M${x} ${y + 32} L${x + 30} ${y + 32}`} stroke="#94a3b8" markerEnd="url(#arrow)" />)}
            {nodes.map(node => <g key={node.x} role={offer ? "button" : undefined} tabIndex={offer ? 0 : undefined} aria-label={`${node.title}: inspect evidence`} onClick={() => { if (offer) onSelect(offer, match, node.x === 290 ? "specifications" : undefined); }} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (offer) onSelect(offer, match, node.x === 290 ? "specifications" : undefined); } }} className={offer ? "cursor-pointer graph-node" : ""}>
              <title>{node.title} · {node.detail}</title><rect x={node.x} y={y} width={node.width} height={66} rx={9} fill={node.x === 290 ? (gateFill[match?.match_status ?? ""]?.[0] ?? "#f8fafc") : node.x === 8 ? "#ffffff" : "#f8fafc"} stroke={node.x === 290 ? (gateFill[match?.match_status ?? ""]?.[1] ?? "#cbd5e1") : "#cbd5e1"} />
              <text x={node.x + 12} y={y + 25} fontSize={12} fontWeight={600} fill="#0f172a">{node.title.length > 28 ? `${node.title.slice(0, 26)}…` : node.title}</text>
              <text x={node.x + 12} y={y + 47} fontSize={10} fill="#475569">{node.detail.length > 35 ? `${node.detail.slice(0, 33)}…` : node.detail}</text>
            </g>)}
            {offer?.evidence.length ? offer.evidence.map((ev, i) => <g key={i} role="button" tabIndex={0} aria-label={`${req.item_name}: ${ev.field_name}, ${ev.verification_status}`} onClick={() => onSelect(offer, match, ev.field_name)} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(offer, match, ev.field_name); } }} className="cursor-pointer graph-node">
              <title>{ev.field_name}: {ev.verification_status} · {ev.source_url}</title><rect x={820 + i % 2 * 124} y={y + Math.floor(i / 2) * 32} width={118} height={28} rx={14} fill={chipColors(ev.verification_status)[0]} stroke="transparent" /><text x={832 + i % 2 * 124} y={y + Math.floor(i / 2) * 32 + 18} fontSize={11} fontWeight={600} fill={chipColors(ev.verification_status)[1]}>{ev.field_name.replaceAll("_", " ")}</text>
            </g>) : <text x={820} y={y + 35} fontSize={11} fill="#92400e">No field evidence available</text>}
          </g>;
        })}
      </svg>
    </div>
  </section>;
}
