"use client";
import { useRef, useState, type KeyboardEvent } from "react";
import { BadgeCheck, Calculator, ClipboardCheck, Equal, ScanSearch, ShieldX } from "lucide-react";

const steps = [
  { id: "extract", n: 1, icon: ScanSearch, title: "Extract & match", body: "Paste a list, CSV, XLSX or PDF. Requirements are parsed, then every live offer passes a deterministic spec gate." },
  { id: "optimise", n: 2, icon: Calculator, title: "Optimise the complete order", body: "CP-SAT solves pack multiples, MOQ, order minimums, shipping thresholds and supplier caps in integer paise." },
  { id: "verify", n: 3, icon: ClipboardCheck, title: "Verify & approve", body: "Inspect field-level source evidence, resolve unknown charges, then sign off. Nothing is sent or ordered for you." },
] as const;

function Illustration({ step }: { step: (typeof steps)[number]["id"] }) {
  if (step === "extract") return <div className="space-y-2">
    <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-semibold text-slate-900">ESP32-WROOM-32 · 38-pin · qty 10</p>
    <ul className="space-y-1.5 pl-4 text-sm">
      <li className="flex items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2"><span>DevKit V1, 38-pin</span><span className="sp-pill sp-pill--ok"><BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" />Exact match</span></li>
      <li className="flex items-center justify-between gap-3 rounded-lg border border-teal-200 bg-teal-50/60 px-3 py-2"><span>DevKitC, 38-pin</span><span className="sp-pill sp-pill--brand"><Equal className="h-3.5 w-3.5" aria-hidden="true" />Spec equivalent</span></li>
      <li className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50/60 px-3 py-2"><span className="line-through decoration-red-400">Dev board, 30-pin</span><span className="sp-pill sp-pill--danger"><ShieldX className="h-3.5 w-3.5" aria-hidden="true" />30 ≠ 38 pins</span></li>
    </ul>
  </div>;
  if (step === "optimise") return <div className="grid gap-4 sm:grid-cols-2">
    <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Constraints solved together</p>
      <ul className="mt-2 flex flex-wrap gap-1.5">{["Pack multiples", "MOQ / MOV", "Free-shipping thresholds", "Max suppliers", "Budget cap", "Delivery deadline", "GST invoice"].map(c => <li key={c} className="sp-pill sp-pill--neutral">{c}</li>)}</ul></div>
    <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Strategies compared</p>
      <ol className="mt-2 space-y-1 text-sm">{["Cheapest Complete Order", "Supplier Consolidation", "Verified-First", "Fastest Verified Delivery", "Balanced Procurement"].map((s, i) => <li key={s} className="flex items-center gap-2"><span className="grid h-5 w-5 place-items-center rounded-full bg-slate-100 text-[11px] font-bold tabular-nums text-slate-600">{i + 1}</span>{s}</li>)}</ol></div>
  </div>;
  return <div className="space-y-2 text-sm">
    {([["Price", "Confirmed", "sp-pill--ok"], ["Stock", "Estimated", "sp-pill--warn"], ["Shipping", "Unknown · confirm with supplier", "sp-pill--warn"], ["Specifications", "Corroborated", "sp-pill--ok"]] as const).map(([f, st, pill]) =>
      <div key={f} className="flex items-center justify-between gap-3 border-b border-slate-100 pb-2"><span className="font-medium text-slate-800">{f}</span><span className={`sp-pill ${pill}`}>{st}</span></div>)}
    <div className="flex items-center justify-between gap-3 rounded-lg bg-slate-900 px-3 py-2 text-white"><span className="font-semibold">RFQ draft</span><span className="text-xs text-amber-200">Awaiting your approval</span></div>
  </div>;
}

export function WorkflowTabs() {
  const [active, setActive] = useState(0);
  const tabs = useRef<Array<HTMLButtonElement | null>>([]);
  function onKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next = event.key === "ArrowRight" || event.key === "ArrowDown" ? (index + 1) % steps.length
      : event.key === "ArrowLeft" || event.key === "ArrowUp" ? (index - 1 + steps.length) % steps.length
      : event.key === "Home" ? 0 : event.key === "End" ? steps.length - 1 : null;
    if (next === null) return;
    event.preventDefault(); setActive(next); tabs.current[next]?.focus();
  }
  const step = steps[active];
  return <div className="mt-6 grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
    <div role="tablist" aria-label="How SourcePilot works" aria-orientation="vertical" className="grid gap-2">
      {steps.map((s, i) => {
        const selected = i === active;
        return <button key={s.id} ref={el => { tabs.current[i] = el; }} role="tab" id={`wf-tab-${s.id}`} aria-selected={selected} aria-controls={`wf-panel-${s.id}`} tabIndex={selected ? 0 : -1}
          onClick={() => setActive(i)} onKeyDown={e => onKey(e, i)}
          className={`group relative flex w-full items-start gap-3 overflow-hidden rounded-xl border p-4 text-left transition-all ${selected ? "border-teal-600 bg-white shadow-[var(--shadow-raised)]" : "border-slate-200 bg-white/60 hover:border-slate-300 hover:bg-white"}`}>
          <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-full text-sm font-bold tabular-nums transition-colors ${selected ? "bg-teal-700 text-white" : "bg-slate-100 text-slate-600 group-hover:bg-slate-200"}`}>{s.n}</span>
          <span className="min-w-0">
            <span className="flex items-center gap-2 text-[15px] font-bold text-slate-900"><s.icon className={`h-4 w-4 ${selected ? "text-teal-700" : "text-slate-400"}`} aria-hidden="true" />{s.title}</span>
            <span className={`mt-1 block text-sm leading-relaxed text-slate-600 ${selected ? "" : "line-clamp-1"}`}>{s.body}</span>
          </span>
          {selected && <span aria-hidden="true" className="absolute inset-y-3 left-0 w-1 rounded-r bg-teal-600" />}
        </button>;
      })}
    </div>
    <div role="tabpanel" id={`wf-panel-${step.id}`} aria-labelledby={`wf-tab-${step.id}`} tabIndex={0} className="sp-card relative p-5">
      <div className="mb-4 flex items-center justify-between gap-2"><p className="text-sm font-bold text-slate-900">Step {step.n} · {step.title}</p><span className="sp-pill sp-pill--neutral">Illustrative</span></div>
      <div key={step.id} className="sp-fade-in"><Illustration step={step.id} /></div>
    </div>
  </div>;
}
