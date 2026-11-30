"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { getDemoComparison, formatINR } from "@/lib/api";
import { ArrowRight, CheckCircle2, FlaskConical, Package, Truck } from "lucide-react";
import type { OptimisationResponse } from "@/types/procurement";

export default function SamplePage() {
  const [result, setResult] = useState<OptimisationResponse | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => { let active = true; getDemoComparison().then(r => { if (active) setResult(r.optimisation); }).catch(e => { if (active) setError(e.message); }); return () => { active = false; }; }, [attempt]);
  return <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
    <div className="sp-page-heading">
    <span className="sp-pill sp-pill--brand"><FlaskConical size={14} aria-hidden="true" />Offline sample · no live credits</span>
    <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-4xl">See the complete-order difference</h1>
    <p className="mt-2 max-w-2xl text-slate-600">These plans use a labelled laboratory demo fixture. Compare costs and suppliers; source freshness and charges must be confirmed before a real purchase.</p>
    </div>
    {error ? <div role="alert" className="sp-callout sp-callout--danger mt-6"><p>{error}</p><button className="sp-button mt-3" onClick={() => { setError(""); setAttempt(a => a + 1); }}>Retry sample</button></div>
      : !result ? <div role="status" aria-label="Computing the offline comparison" className="mt-6 grid gap-3 md:grid-cols-2">{[0, 1, 2, 3].map(i => <div key={i} className="sp-card p-6"><div className="sp-skeleton h-4 w-40" /><div className="sp-skeleton mt-4 h-8 w-48" /><div className="sp-skeleton mt-3 h-3 w-full" /></div>)}</div>
      : <>
        <div className="sp-card mt-6 flex flex-wrap items-center justify-between gap-3 p-4"><p className="text-sm text-slate-700">Cheapest individual item picks <span className="text-slate-500">(naive baseline)</span></p><p className="text-xl font-bold tabular-nums">{formatINR(result.naive_baseline_paise)}</p><p className="w-full text-xs text-slate-500">Complete-order strategies below include pack sizes, order minimums and known shipping.</p></div>
        {!result.plans.length && <div className="sp-callout sp-callout--warn mt-4" role="status"><h2 className="font-semibold">No sample plans are available</h2><p className="mt-1 text-sm">Try computing the sample again, or start with your own requirements.</p><button className="sp-button mt-3" onClick={() => { setResult(null); setAttempt(value => value + 1); }}>Recompute sample</button></div>}
        <div className="mt-4 grid gap-5 md:grid-cols-2">{result.plans.map(plan => <article key={plan.id} className={`sp-card overflow-hidden p-5 sm:p-6 ${plan.is_recommended ? "border-teal-600 border-t-4" : "border-t-4 border-t-slate-200"}`}>
          <div className="flex flex-wrap items-start justify-between gap-2"><h2 className="font-semibold text-slate-900">{plan.label}</h2>{plan.is_recommended && <span className="sp-pill sp-pill--brand"><CheckCircle2 size={13} aria-hidden="true" />Recommended</span>}</div>
          <p className="mt-3 text-3xl font-bold tracking-tight tabular-nums">{formatINR(plan.total_known_cost_paise)}</p>
          <p className="mt-1 text-xs text-slate-500">Known landed cost</p>
          <dl className="my-4 grid grid-cols-2 gap-3 border-y border-slate-100 py-3 text-xs"><div><dt className="flex items-center gap-1.5 text-slate-500"><Package size={13} aria-hidden="true" />Items</dt><dd className="mt-1 font-semibold tabular-nums">{formatINR(plan.total_items_cost_paise)}</dd></div><div><dt className="flex items-center gap-1.5 text-slate-500"><Truck size={13} aria-hidden="true" />Known shipping</dt><dd className="mt-1 font-semibold tabular-nums">{plan.supplier_summaries.some(s => s.shipping_unknown) ? "Needs confirmation" : formatINR(plan.total_shipping_paise)}</dd></div></dl>
          <p className="mt-1 flex flex-wrap gap-1.5 text-sm"><span className="sp-pill sp-pill--neutral">{plan.supplier_count} suppliers</span>{plan.is_partial ? <span className="sp-pill sp-pill--warn">Conditional plan</span> : <span className="sp-pill sp-pill--ok">All requirements covered</span>}{plan.unverified_charge_flags.length > 0 && <span className="sp-pill sp-pill--warn">{plan.unverified_charge_flags.length} to review</span>}</p>
          <p className="mt-3 text-sm leading-relaxed text-slate-700">{plan.explanation_summary}</p>
        </article>)}</div>
      </>}
    <div className="mt-8 flex flex-wrap gap-3"><Link className="sp-button sp-button--primary" href="/projects/new">Source your own list<ArrowRight size={16} aria-hidden="true" /></Link><Link className="sp-button" href="/projects/new?mode=quotation">Check a quotation</Link></div>
  </div>;
}
