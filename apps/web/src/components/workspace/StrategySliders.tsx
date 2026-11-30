"use client";
import type { OptimisationWeights } from "@/types/procurement";

const defaults = { cost: 1, suppliers: 15000, evidence: 25000, speed: 5000 };
export function StrategySliders({ onRun, disabled, disabledReason, initialWeights }: {
  onRun: (weights: OptimisationWeights) => void; disabled: boolean;
  disabledReason?: string;
  initialWeights?: OptimisationWeights | null;
}) {
  const weights = initialWeights ?? defaults;
  function submit(next: OptimisationWeights) {
    // The parent immediately claims the operation and owns the entire debounce lifecycle.
    onRun(next);
  }
  return <section className="sp-card p-4 sm:p-5 no-print" aria-labelledby="priorities-title">
    <div className="flex flex-wrap items-baseline justify-between gap-2"><div><h2 id="priorities-title" className="font-bold">What matters most?</h2><p className="text-xs text-slate-500">Priorities re-solve the Balanced plan only. Hard constraints always apply.</p></div><span className="sp-pill sp-pill--neutral">Balanced strategy</span></div>
    <div className="mt-3 flex flex-wrap gap-2">{([
      ["Balanced", defaults], ["Lower cost", { cost: 5, suppliers: 5000, evidence: 15000, speed: 1000 }],
      ["Fewer suppliers", { cost: 1, suppliers: 100000, evidence: 25000, speed: 5000 }],
      ["Faster delivery", { cost: 1, suppliers: 10000, evidence: 25000, speed: 25000 }],
    ] as const).map(([label, preset]) => <button key={label} type="button" className="sp-button sp-button--sm rounded-full" disabled={disabled} aria-pressed={(["cost", "suppliers", "evidence", "speed"] as const).every(k => weights[k] === preset[k])} onClick={() => submit(preset)}>{label}</button>)}</div>
    <div className="mt-4 grid gap-5 sm:grid-cols-2 xl:grid-cols-4">{([
      ["cost", "Cost priority", 0.1, 5, 0.1], ["suppliers", "Supplier consolidation", 0, 100000, 1000],
      ["evidence", "Evidence strictness", 0, 100000, 1000], ["speed", "Delivery speed", 0, 25000, 500],
    ] as const).map(([key, label, min, max, step]) => <div key={key}><div className="flex justify-between gap-2 text-sm"><label htmlFor={"priority-" + key} className="font-semibold">{label}</label><output htmlFor={"priority-" + key} className="sp-pill sp-pill--neutral">{weights[key] / max < .34 ? "Low" : weights[key] / max < .67 ? "Medium" : "High"}</output></div><input className="mt-3 w-full accent-teal-600" id={"priority-" + key} type="range" min={min} max={max} step={step} value={weights[key]} onChange={e => submit({ ...weights, [key]: Number(e.target.value) })} disabled={disabled} /></div>)}</div>
    <p className="mt-3 text-xs text-slate-600" role="status">{disabled ? (disabledReason || "Save pending edits or resolve infeasibility to adjust priorities.") : "Low–High shows independent priorities, not percentage shares. Changes update the balanced plan."}</p>
  </section>;
}
