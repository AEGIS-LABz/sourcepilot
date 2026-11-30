"use client";

import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { evidenceCoverage, formatINR, hasUnknownShipping } from "@/lib/api";
import type { OptimisationResponse, PurchasingPlan } from "@/types/procurement";

const COLORS = { items: "#263d35", shipping: "#f59e0b", baseline: "#8a998b", verified: "#263d35", partial: "#d97706", unknown: "#8a998b" };

type Datum = {
  id: string; name: string; itemsINR?: number; shippingINR?: number; baselineINR?: number;
  cost: number; suppliers?: number; coverage: number | null; partial: boolean;
  shippingUnknown?: boolean;
  /** Original server values in paise, used for every formatted label. */
  paise: { items?: number; shipping?: number; total: number };
};

const compactINR = (value: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", notation: "compact", maximumFractionDigits: 1 }).format(value);

function TooltipCard({ title, rows, footer }: { title: string; rows: Array<[string, string, string?]>; footer?: string }) {
  return <div className="min-w-48 rounded-lg border border-slate-200 bg-white/95 p-3 text-xs shadow-lg backdrop-blur">
    <p className="font-semibold text-slate-900">{title}</p>
    <dl className="mt-1.5 space-y-1">{rows.map(([label, value, color]) => <div key={label} className="flex items-center justify-between gap-4">
      <dt className="flex items-center gap-1.5 text-slate-500">{color && <span className="h-2 w-2 rounded-sm" style={{ background: color }} aria-hidden="true" />}{label}</dt>
      <dd className="font-semibold tabular-nums text-slate-900">{value}</dd>
    </div>)}</dl>
    {footer && <p className="mt-1.5 border-t border-slate-100 pt-1.5 text-[11px] text-slate-500">{footer}</p>}
  </div>;
}

function LegendRow({ items }: { items: Array<[string, string]> }) {
  return <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">{items.map(([label, color]) => <li key={label} className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: color }} aria-hidden="true" />{label}</li>)}</ul>;
}

export function ParetoChart({ plans, naiveBaselinePaise, naiveDetails, onSelectPlan, selectedPlanId = null }: {
  plans: PurchasingPlan[]; naiveBaselinePaise: number | null;
  naiveDetails?: OptimisationResponse["naive_baseline_details"];
  onSelectPlan?: (id: string) => void;
  selectedPlanId?: string | null;
}) {
  // Display-only unit conversion of server totals (paise → rupees) for chart axes.
  const data: Datum[] = plans.map(p => ({
    id: p.id, name: p.label.replace(" Procurement", "").replace(" Complete Order", ""),
    itemsINR: p.total_items_cost_paise / 100, shippingINR: p.total_shipping_paise / 100,
    cost: p.total_known_cost_paise / 100, suppliers: p.supplier_count,
    coverage: evidenceCoverage(p.evidence_confirmed_ratio), partial: p.is_partial,
    shippingUnknown: hasUnknownShipping(p),
    paise: { items: p.total_items_cost_paise, shipping: p.total_shipping_paise, total: p.total_known_cost_paise },
  }));
  const bars: Datum[] = [...data];
  if (naiveBaselinePaise !== null) bars.push({
    id: "baseline", name: "Naive unit price", itemsINR: naiveDetails ? naiveDetails.items_paise / 100 : undefined,
    shippingINR: naiveDetails ? naiveDetails.shipping_paise / 100 : undefined,
    baselineINR: naiveDetails ? undefined : naiveBaselinePaise / 100,
    cost: naiveBaselinePaise / 100, suppliers: naiveDetails?.supplier_count, coverage: null, partial: false,
    shippingUnknown: naiveDetails?.shipping_unknown,
    paise: { items: naiveDetails?.items_paise, shipping: naiveDetails?.shipping_paise, total: naiveBaselinePaise },
  });
  const pointColor = (p: Datum) => p.coverage === null ? COLORS.unknown : p.coverage >= 80 ? COLORS.verified : COLORS.partial;
  const minCost = data.length ? Math.min(...data.map(d => d.cost)) : 0;
  const maxCost = Math.max(...data.map(d => d.cost), 0);
  const costPadding = Math.max(100, maxCost * 0.1);
  const costDomain: [number, number] = [Math.max(0, minCost - costPadding), maxCost + costPadding];

  return <section className="grid gap-4 xl:grid-cols-2" aria-label="Strategy trade-offs">
    <figure className="sp-card sp-chart relative m-0 min-w-0 p-4">
      <figcaption>
        <h3 className="text-sm font-bold text-slate-900">Complete-order cost breakdown</h3>
        <p className="mt-0.5 text-xs text-slate-500">Known items and shipping per strategy. Unverified charges are excluded, not zeroed.</p>
      </figcaption>
      <div className="mt-3 h-72" aria-hidden="true"><ResponsiveContainer width="100%" height="100%">
        <BarChart data={bars} margin={{ top: 8, right: 8, left: 0, bottom: 28 }} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="#eef2f6" />
          <XAxis dataKey="name" tickLine={false} axisLine={{ stroke: "#e2e8f0" }} interval={0} angle={-14} textAnchor="end" height={48} />
          <YAxis tickLine={false} axisLine={false} width={64} tickFormatter={v => compactINR(Number(v))} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={({ active, payload }) => {
            const d = payload?.[0]?.payload as Datum | undefined;
            if (!active || !d) return null;
            return <TooltipCard title={d.name} rows={[
              ...(d.paise.items !== undefined ? [["Items", formatINR(d.paise.items), COLORS.items] as [string, string, string]] : []),
              ["Shipping", d.shippingUnknown ? "Unknown · confirm" : formatINR(d.paise.shipping), COLORS.shipping],
              ["Known total", formatINR(d.paise.total)],
            ]} footer={d.baselineINR !== undefined ? "Baseline breakdown unavailable" : undefined} />;
          }} />
          <Bar dataKey="itemsINR" stackId="cost" name="Items" fill={COLORS.items} radius={[0, 0, 3, 3]}>
            {bars.map(b => <Cell key={b.id} fill={b.id === "baseline" ? "#64748b" : COLORS.items} fillOpacity={selectedPlanId && b.id !== selectedPlanId && b.id !== "baseline" ? 0.45 : 1} />)}
          </Bar>
          <Bar dataKey="shippingINR" stackId="cost" name="Known shipping" fill={COLORS.shipping} radius={[3, 3, 0, 0]}>
            {bars.map(b => <Cell key={b.id} fill={COLORS.shipping} fillOpacity={selectedPlanId && b.id !== selectedPlanId && b.id !== "baseline" ? 0.45 : 1} />)}
          </Bar>
          {naiveBaselinePaise !== null && !naiveDetails && <Bar dataKey="baselineINR" name="Baseline" fill={COLORS.baseline} radius={[3, 3, 3, 3]} />}
        </BarChart>
      </ResponsiveContainer></div>
      <LegendRow items={[["Items", COLORS.items], ["Known shipping", COLORS.shipping], ...(naiveBaselinePaise === null ? [] : naiveDetails ? [["Naive baseline items", "#64748b"] as [string, string]] : [["Naive baseline (total only)", COLORS.baseline] as [string, string]])]} />
      <details className="no-print mt-1 text-xs"><summary className="flex min-h-11 cursor-pointer items-center font-semibold text-slate-600">View as table</summary><div className="overflow-x-auto"><table className="w-full text-left tabular-nums [&_td]:border-t [&_td]:border-slate-100 [&_td]:py-1.5 [&_td]:pr-3 [&_th]:pb-1 [&_th]:pr-3 [&_th]:font-semibold [&_th]:text-slate-500"><caption className="sr-only">Known cost by strategy</caption><thead><tr><th>Strategy</th><th>Items</th><th>Shipping</th><th>Total</th></tr></thead>
        <tbody>{bars.map(b => <tr key={b.id}><td>{b.name}</td><td>{formatINR(b.paise.items)}</td><td>{b.shippingUnknown ? "Unknown · confirm" : formatINR(b.paise.shipping)}</td><td>{formatINR(b.paise.total)}</td></tr>)}</tbody></table></div></details>
    </figure>

    <figure className="sp-card sp-chart relative m-0 min-w-0 p-4">
      <figcaption>
        <h3 className="text-sm font-bold text-slate-900">Strategy map · cost vs. suppliers</h3>
        <p className="mt-0.5 text-xs text-slate-500">Bigger points have more confirmed evidence. Select a point or a strategy below.</p>
      </figcaption>
      <div className="mt-3 h-72" aria-hidden="true"><ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 12, right: 20, left: 0, bottom: 24 }}>
          <CartesianGrid stroke="#eef2f6" />
          <XAxis type="number" dataKey="cost" name="Known landed cost" tickLine={false} axisLine={{ stroke: "#e2e8f0" }} tickFormatter={v => compactINR(Number(v))} domain={costDomain} tickCount={4} minTickGap={24} label={{ value: "Known landed cost", position: "bottom", offset: 6 }} />
          <YAxis type="number" dataKey="suppliers" name="Suppliers" tickLine={false} axisLine={false} allowDecimals={false} width={40} domain={[0, "dataMax + 1"]} label={{ value: "Suppliers", angle: -90, position: "insideLeft", offset: 12 }} />
          <ZAxis dataKey="coverage" name="Evidence coverage" unit="%" range={[90, 420]} domain={[0, 100]} />
          <Tooltip cursor={{ strokeDasharray: "3 3", stroke: "#8a998b" }} content={({ active, payload }) => {
            const point = payload?.[0]?.payload as Datum | undefined;
            if (!active || !point) return null;
            return <TooltipCard title={point.name} rows={[["Known cost", formatINR(point.paise.total)], ["Suppliers", String(point.suppliers ?? "Unknown")], ["Evidence", point.coverage == null ? "Unknown" : `${point.coverage.toFixed(0)}%`, pointColor(point)]]} footer={point.partial ? "Conditional plan · review constraints and coverage" : "Click to select this plan"} />;
          }} />
          <Scatter data={data} name="Strategies" onClick={point => { const record = point.payload as { id?: string } | undefined; if (record?.id) onSelectPlan?.(record.id); }}>
            {data.map(p => <Cell key={p.id} fill={pointColor(p)} stroke={p.id === selectedPlanId ? "#0f172a" : "#ffffff"} strokeWidth={p.id === selectedPlanId ? 3 : 2} cursor="pointer" />)}
          </Scatter>
        </ScatterChart>
      </ResponsiveContainer></div>
      <LegendRow items={[["≥ 80% evidence", COLORS.verified], ["< 80% evidence", COLORS.partial], ["Evidence unknown", COLORS.unknown]]} />
      <div className="mt-3 flex flex-wrap gap-1.5 no-print" role="group" aria-label="Select strategy">
        {plans.map(p => <button key={p.id} type="button" aria-pressed={p.id === selectedPlanId} onClick={() => onSelectPlan?.(p.id)}
          className={`min-h-9 rounded-full border px-3 text-xs font-semibold transition-colors ${p.id === selectedPlanId ? "border-teal-700 bg-teal-700 text-white" : "border-slate-200 bg-white text-slate-700 hover:border-teal-600 hover:text-teal-900"}`}>{p.label}</button>)}
      </div>
      <details className="no-print mt-1 text-xs"><summary className="flex min-h-11 cursor-pointer items-center font-semibold text-slate-600">View as table</summary><div className="overflow-x-auto"><table className="w-full text-left tabular-nums [&_td]:border-t [&_td]:border-slate-100 [&_td]:py-1.5 [&_td]:pr-3 [&_th]:pb-1 [&_th]:pr-3 [&_th]:font-semibold [&_th]:text-slate-500"><caption className="sr-only">Strategy trade-offs</caption><thead><tr><th>Strategy</th><th>Known cost</th><th>Suppliers</th><th>Evidence</th></tr></thead>
        <tbody>{data.map(d => <tr key={d.id}><td>{d.name}</td><td>{formatINR(d.paise.total)}</td><td>{d.suppliers ?? "Unknown"}</td><td>{d.coverage == null ? "Unknown" : `${d.coverage.toFixed(0)}%`}</td></tr>)}</tbody></table></div></details>
    </figure>
  </section>;
}
