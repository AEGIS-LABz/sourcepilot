import { evidenceCoverage, formatINR } from "@/lib/api";
import type { ProjectDetail, PurchasingPlan } from "@/types/procurement";
import { ReadinessBadge } from "@/components/workspace/StatusBadges";
import { ProofThumbnails, type ProofImage } from "@/components/workspace/UpcomingCapabilities";

export function ApprovalView({ project, plan, unsaved = false, proofs }: {
  project: ProjectDetail; plan: PurchasingPlan | null; unsaved?: boolean;
  /** Optional captured screenshots attached to the selected plan lines. */
  proofs?: ProofImage[];
}) {
  const drafts = project.action_drafts.filter(draft => !draft.plan_id || draft.plan_id === plan?.id);
  const coverage = plan ? evidenceCoverage(plan.evidence_confirmed_ratio) : null;
  return <section className="approval-report sp-card p-5 sm:p-6" aria-labelledby="approval-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <p className="sp-eyebrow">Approval report</p>
        <h2 id="approval-title" className="mt-1 text-xl font-bold tracking-tight">Institutional purchasing approval</h2>
        <p className="mt-1 text-sm text-slate-700">{project.title} · {project.source_type === "demo_snapshot" ? "Offline demo snapshot" : "Sourcing workspace"}</p>
        <p className="mt-1 break-all text-xs text-slate-500">Saved project revision {project.input_revision ?? "Legacy"} · plan {plan?.id ?? "None"}</p>
      </div>
      {plan?.decision_readiness && <ReadinessBadge readiness={plan.decision_readiness} />}
    </div>
    {unsaved && <p className="mt-4 rounded-lg border-2 border-red-600 bg-red-50 p-3 font-bold text-red-800">UNSAVED EDITS — this saved report does not include pending changes and is not ready for sign-off.</p>}
    {!plan ? <p className="mt-4 text-sm text-slate-600">No purchasing plan available. Run research and solve before approval.</p> : <>
      <dl className="my-5 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <div className="rounded-lg bg-slate-50 p-3"><dt className="sp-kpi-label">Selected strategy</dt><dd className="mt-0.5 font-bold">{plan.label}</dd></div>
        <div className="rounded-lg bg-slate-50 p-3"><dt className="sp-kpi-label">Known landed cost</dt><dd className="mt-0.5 font-bold tabular-nums">{formatINR(plan.total_known_cost_paise)}</dd></div>
        <div className="rounded-lg bg-slate-50 p-3"><dt className="sp-kpi-label">Budget</dt><dd className="mt-0.5 font-bold tabular-nums">{project.constraints.budget_paise === null ? "No cap" : formatINR(project.constraints.budget_paise)}</dd></div>
        <div className="rounded-lg bg-slate-50 p-3"><dt className="sp-kpi-label">Evidence coverage</dt><dd className="mt-0.5 font-bold tabular-nums">{coverage == null ? "Unknown" : `${coverage.toFixed(0)}%`}</dd></div>
      </dl>
      <div className="space-y-2">
        {plan.is_partial && <p className="sp-callout sp-callout--warn font-bold">PARTIAL PLAN · {plan.uncovered_requirement_ids.length} uncovered requirements. Review before sign-off.</p>}
        {(plan.budget_shortfall_paise ?? 0) > 0 && <p className="sp-callout sp-callout--danger font-bold">BUDGET EXCEPTION · {formatINR(plan.budget_shortfall_paise)} over the saved budget. Explicit budget approval is required.</p>}
        {!!plan.relaxed_constraints?.length && <p className="sp-callout sp-callout--warn font-bold">Relaxed constraints: {plan.relaxed_constraints.join(", ")}. This is a conditional plan.</p>}
        {plan.decision_readiness && <p className="text-sm font-semibold">Decision status: {plan.decision_readiness.replaceAll("_", " ")}</p>}
      </div>
      {plan.unverified_charge_flags.length > 0 && <ul className="my-3 list-disc space-y-0.5 pl-5 text-sm text-amber-900">{plan.unverified_charge_flags.map(flag => <li key={flag}>{flag}</li>)}</ul>}
      <div className="sp-table-wrap mt-4"><table className="sp-table"><thead><tr><th>Supplier / item</th><th>Packs × size</th><th className="num">Known subtotal</th><th>Source</th></tr></thead><tbody>{plan.line_items.map(line => <tr key={`${line.offer_id}-${line.requirement_id}`}><td><span className="font-semibold">{line.item_name}</span><br /><span className="text-xs text-slate-500">{line.supplier_name}</span></td><td className="whitespace-nowrap">{line.packs_to_buy} × {line.pack_size} {line.required_unit ?? "pcs"}</td><td className="num font-semibold">{formatINR(line.line_subtotal_paise)}</td><td><a href={line.offer_url} className="break-all text-xs text-teal-800 hover:underline">{line.offer_url}</a></td></tr>)}</tbody></table></div>
      <ul className="mt-4 space-y-1 text-sm">{plan.supplier_summaries.map(s => <li key={s.supplier_domain}><strong>{s.supplier_name}</strong>: shipping {s.shipping_unknown ? <span className="font-semibold text-amber-900">Unknown — confirmation required</span> : <span className="tabular-nums">{formatINR(s.shipping_paise)}</span>} · known total <span className="tabular-nums">{formatINR(s.supplier_total_paise)}</span></li>)}</ul>
      {proofs?.length ? <div className="mt-5"><ProofThumbnails proofs={proofs} title="Visual proof pack" /></div> : null}
    </>}
    <h3 className="mt-6 font-bold">Action sign-off for this plan</h3>
    {drafts.length ? drafts.map(d => <div className="mt-3 border-t border-slate-200 pt-3" key={d.id}>
      <p className="flex flex-wrap items-center gap-2 text-sm font-semibold">{d.subject}<span className={`sp-pill ${d.user_approved ? "sp-pill--ok" : "sp-pill--warn"}`}>{d.user_approved ? "Approved saved revision" : "Awaiting approval"}</span></p>
      <p className="mt-1 break-all text-xs text-slate-500">Draft revision {d.revision ?? "Legacy"} · Plan {d.plan_id ?? "Not attached"}{d.approved_at ? ` · ${new Date(d.approved_at).toLocaleString()} · ${d.approved_by ?? "Approver not recorded"}` : ""}</p>
      <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed">{d.body_markdown}</p>
    </div>) : <p className="mt-1 text-sm text-slate-500">No action drafts are attached to this selected plan.</p>}
    <div className="mt-8 grid gap-8 border-t border-slate-300 pt-5 text-sm sm:grid-cols-2"><p>Prepared by: __________________<br /><br />Date: __________________</p><p>Approver / signature: __________________<br /><br />Institution / department: __________________</p></div>
  </section>;
}
