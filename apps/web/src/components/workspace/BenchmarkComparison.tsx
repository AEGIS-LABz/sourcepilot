"use client";
import { useEffect, useState } from "react";
import { Info } from "lucide-react";
import { Boxes, PackageCheck, Truck } from "lucide-react";
import { formatINR, getDemoComparison } from "@/lib/api";
import type { OptimisationResponse } from "@/types/procurement";

type Column = {
  key: "naive" | "complete";
  title: string;
  caption: string;
  total: number | null | undefined;
  items: number | null | undefined;
  shipping: number | null | undefined;
  suppliers: number | null | undefined;
};

/** Visual width only (share of the larger server total). No prices are derived here. */
function share(value: number | null | undefined, scale: number) {
  return typeof value === "number" && scale > 0 ? `${Math.max(2, Math.min(100, (value / scale) * 100))}%` : "0%";
}

const drivers = [
  { key: "packs", label: "Pack sizes", body: "A cheaper listing sold in packs of 5 or 10 can cost more for the quantity you need. CP-SAT buys whole packs and counts the excess." },
  { key: "moq", label: "MOQ & order minimums", body: "Minimum order quantities and minimum order values can make a low unit price unusable unless the cart is consolidated." },
  { key: "shipping", label: "Shipping thresholds", body: "Splitting a cart across many sellers multiplies shipping. Consolidating can cross a free-shipping threshold instead." },
] as const;

type Metric = "total" | "items" | "shipping";

export function BenchmarkComparison() {
  const [data, setData] = useState<OptimisationResponse | null>(null);
  const [metric, setMetric] = useState<Metric>("total");
  const [hovered, setHovered] = useState<Column["key"] | null>(null);
  const [driver, setDriver] = useState<(typeof drivers)[number]["key"]>("packs");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => { let active = true; getDemoComparison().then(res => { if (active) setData(res.optimisation); }).catch(e => { if (active) setError(e instanceof Error ? e.message : "Benchmark unavailable"); }); return () => { active = false; }; }, [attempt]);
  const plan = data?.plans.find(p => p.strategy_name === "cheapest_complete");
  const naive = data?.naive_baseline_details;
  const columns: Column[] = [
    { key: "naive", title: "Lowest unit price", caption: "Cheapest listing per item, ordered separately", total: data?.naive_baseline_paise, items: naive?.items_paise, shipping: naive?.shipping_unknown ? null : naive?.shipping_paise, suppliers: naive?.supplier_count },
    { key: "complete", title: "Complete-order CP-SAT", caption: "Packs, MOQ and shipping solved together", total: plan?.total_known_cost_paise, items: plan?.total_items_cost_paise, shipping: plan?.supplier_summaries.some(s => s.shipping_unknown) ? null : plan?.total_shipping_paise, suppliers: plan?.supplier_count },
  ];
  const scale = Math.max(...columns.map(c => (typeof c.total === "number" ? c.total : 0)));
  const metricValue = (c: Column) => metric === "total" ? c.total : metric === "items" ? c.items : c.shipping;
  const metricScale = Math.max(...columns.map(c => { const v = metricValue(c); return typeof v === "number" ? v : 0; }));

  return <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 text-white shadow-2xl shadow-slate-900/20">
    <div className="border-b border-white/10 px-5 py-4 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-teal-300">The complete-order difference</p>
        <span className="rounded-full border border-amber-300/40 bg-amber-300/10 px-2 py-0.5 text-[11px] font-semibold text-amber-200">Offline fixture</span>
      </div>
      <h2 className="mt-2 text-lg font-bold tracking-tight sm:text-xl">A low unit price is only the start.</h2>
      <p className="mt-1 text-xs text-slate-400">10-SKU pilot batch · 1 unit per SKU · deterministic CP-SAT totals from the API</p>
    </div>
    {!error && <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-5 py-3 sm:px-6">
      <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400" id="bench-metric-label">Compare by</span>
      <div className="inline-grid grid-flow-col gap-1 rounded-lg bg-white/5 p-1" role="group" aria-labelledby="bench-metric-label">
        {(["total", "items", "shipping"] as const).map(m => <button key={m} type="button" aria-pressed={metric === m} onClick={() => setMetric(m)}
          className={`min-h-9 rounded-md px-3 text-xs font-semibold transition-colors ${metric === m ? "bg-white text-slate-950" : "text-slate-300 hover:bg-white/10 hover:text-white"}`}>{m === "total" ? "Landed total" : m === "items" ? "Items" : "Shipping"}</button>)}
      </div>
    </div>}
    {error ? <div className="p-6 text-sm text-amber-200" role="alert"><p>The comparison is temporarily unavailable. Reconnect and try again.</p><button type="button" className="sp-button mt-4 border-white/30 bg-white/10 text-white hover:bg-white/20" onClick={() => { setError(""); setAttempt(value => value + 1); }}>Retry comparison</button></div>
      : <div className="grid gap-px bg-white/10 sm:grid-cols-2" aria-live="polite" aria-busy={!data}>
        {columns.map(col => {
          const complete = col.key === "complete";
          const dim = hovered !== null && hovered !== col.key;
          return <section key={col.key} aria-label={col.title} onMouseEnter={() => setHovered(col.key)} onMouseLeave={() => setHovered(null)} onFocus={() => setHovered(col.key)} onBlur={() => setHovered(null)}
            className={`p-5 transition-opacity duration-200 sm:p-6 ${complete ? "bg-teal-950/60" : "bg-slate-950"} ${dim ? "opacity-60" : "opacity-100"}`}>
            <p className={`flex items-center gap-1.5 text-xs font-semibold ${complete ? "text-teal-200" : "text-slate-300"}`}>
              {complete ? <PackageCheck className="h-3.5 w-3.5" aria-hidden="true" /> : <Boxes className="h-3.5 w-3.5" aria-hidden="true" />}{col.title}
            </p>
            <p key={metric} className="sp-fade-in mt-2 text-[28px] font-bold leading-none tracking-tight tabular-nums">{data ? formatINR(metricValue(col)) : <span className="inline-block h-7 w-32 animate-pulse rounded bg-white/10" />}</p>
            <p className="mt-1.5 text-[11px] text-slate-400">{metric === "total" ? "Known landed cost" : metric === "items" ? "Known item cost" : "Known shipping"}</p>
            <div className="mt-4 h-2 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
              {metric === "total" ? <div className="flex h-full">
                <div className={`benchmark-bar h-full ${complete ? "bg-teal-400" : "bg-slate-300"}`} style={{ width: share(col.items, scale) }} />
                <div className="benchmark-bar h-full bg-amber-400" style={{ width: share(col.shipping, scale) }} />
              </div> : <div className={`benchmark-bar h-full rounded-full ${metric === "shipping" ? "bg-amber-400" : complete ? "bg-teal-400" : "bg-slate-300"}`} style={{ width: share(metricValue(col), metricScale) }} />}
            </div>
            <dl className="mt-3 space-y-1.5 text-xs">
              <div className="flex justify-between gap-3"><dt className="flex items-center gap-1.5 text-slate-400"><span className={`h-2 w-2 rounded-sm ${complete ? "bg-teal-400" : "bg-slate-300"}`} aria-hidden="true" />Items</dt><dd className="tabular-nums">{formatINR(col.items)}</dd></div>
              <div className="flex justify-between gap-3"><dt className="flex items-center gap-1.5 text-slate-400"><Truck className="h-3 w-3 text-amber-400" aria-hidden="true" />Shipping</dt><dd className="tabular-nums">{formatINR(col.shipping)}</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-slate-400">Supplier carts</dt><dd className="tabular-nums">{col.suppliers ?? "Unknown"}</dd></div>
            </dl>
            <p className="mt-3 text-[11px] leading-relaxed text-slate-400">{col.caption}</p>
          </section>;
        })}
      </div>}
    <div className="border-t border-white/10 px-5 py-4 sm:px-6">
      <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400"><Info className="h-3.5 w-3.5" aria-hidden="true" />What drives the gap</p>
      <div className="mt-2 flex flex-wrap gap-1.5" role="group" aria-label="Cost drivers">
        {drivers.map(d => <button key={d.key} type="button" aria-pressed={driver === d.key} aria-controls="bench-driver" onClick={() => setDriver(d.key)}
          className={`min-h-9 rounded-full border px-3 text-xs font-semibold transition-colors ${driver === d.key ? "border-teal-300 bg-teal-300/15 text-teal-100" : "border-white/15 text-slate-300 hover:border-white/30 hover:text-white"}`}>{d.label}</button>)}
      </div>
      <p id="bench-driver" key={driver} aria-live="polite" className="sp-fade-in mt-2 text-xs leading-relaxed text-slate-300">{drivers.find(d => d.key === driver)?.body}</p>
      <p className="mt-3 text-[11px] leading-relaxed text-slate-400">Both totals come from the solver. Unknown shipping stays unknown and is never counted as zero.</p>
    </div>
  </div>;
}
