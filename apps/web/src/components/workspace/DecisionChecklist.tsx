"use client";
import { formatINR } from "@/lib/api";
import type { FieldEvidence, NormalizedOffer, ProjectDetail, PurchasingPlan } from "@/types/procurement";

const fields: FieldEvidence["field_name"][] = ["price", "stock", "specifications", "shipping", "gst", "delivery_estimate"];
export function DecisionChecklist({ project, plan, unsaved, onInspect }: {
  project: ProjectDetail; plan: PurchasingPlan | null; unsaved: boolean;
  onInspect: (offer: NormalizedOffer, field?: FieldEvidence["field_name"]) => void;
}) {
  return <section className="rounded-xl border border-slate-200 bg-white p-5" aria-labelledby="decision-checklist-title">
    <h2 id="decision-checklist-title" className="text-lg font-bold">Review before sign-off</h2>
    <p className="mt-1 text-sm text-slate-600">Resolve or explicitly review the conditions on this saved plan. Unknown amounts remain excluded from its known cost.</p>
    {unsaved && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-semibold text-amber-900">Save pending requirements and action drafts before exporting or printing.</p>}
    {!plan ? <p className="mt-3 text-sm text-amber-900">No purchasing plan is selected. Research supplier offers and compare plans first.</p> : <>
      {!plan.decision_readiness && <p className="mt-3 text-sm text-amber-900">This is an earlier plan format. Re-solve to refresh field evidence and decision-readiness checks.</p>}
      {(plan.budget_shortfall_paise ?? 0) > 0 && <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm font-semibold text-red-800">Budget exception: {formatINR(plan.budget_shortfall_paise)} over budget. Review the budget before signing this plan.</p>}
      {!!plan.uncovered_requirement_ids.length && <p className="mt-3 text-sm text-red-800">Uncovered requirements: {plan.uncovered_requirement_ids.map(id => project.requirements.find(row => row.id === id)?.item_name ?? id).join(", ")}.</p>}
      {!!plan.relaxed_constraints?.length && <p className="mt-3 text-sm text-amber-900">Relaxed constraints: {plan.relaxed_constraints.join(", ")}. This plan requires an exception decision.</p>}
      <p className="mt-3 text-sm text-slate-600">Fresh confirmed field observations: <strong>{plan.evidence_confirmed_fields ?? "Unknown"} / {plan.evidence_required_fields ?? "Unknown"}</strong>. Demo observations are labelled separately and do not count as live proof.</p>
      <div className="mt-4 grid gap-3">{plan.line_items.filter(line => line.evidence_warnings.length).map(line => {
        const offer = (project.offers_by_req[line.requirement_id] ?? []).find(candidate => candidate.id === line.offer_id);
        return <article className="rounded-lg border border-amber-200 bg-amber-50/40 p-3" key={line.offer_id + line.requirement_id}><h3 className="text-sm font-semibold">{line.item_name} · {line.supplier_name}</h3><div className="mt-2 grid gap-2">{line.evidence_warnings.map((warning, index) => {
          const field = fields.find(candidate => warning.toLowerCase().startsWith(candidate.replaceAll("_", " ")) || warning.toLowerCase().startsWith(candidate));
          return <div key={index} className="flex flex-wrap items-center justify-between gap-2 text-sm"><span>{warning}</span>{offer && <button type="button" className="sp-button bg-white" onClick={() => onInspect(offer, field)}>Inspect source</button>}</div>;
        })}</div></article>;
      })}</div>
      {!plan.line_items.some(line => line.evidence_warnings.length) && plan.decision_readiness === "ready" && <p className="mt-3 text-sm font-semibold text-teal-800">Saved evidence checks are complete. Review the selected quantities and supplier terms before approving.</p>}
    </>}
  </section>;
}
