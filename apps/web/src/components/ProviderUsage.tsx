"use client";
import { useEffect, useState } from "react";
import { Gauge, RefreshCw } from "lucide-react";
import { API_BASE } from "@/lib/api";
interface Usage { daily_limit: number; reserved_credits: number; remaining_allowance: number; note: string; reservations: { id: string; reserved_credits: number; actual_known_credits: number | null; outcome: string; created_at: string }[] }
export function ProviderUsage() {
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => { let active = true; fetch(`${API_BASE}/api/v1/usage`, { cache: "no-store" }).then(async r => { if (!r.ok) throw new Error("Credit allowance could not be loaded."); return r.json(); }).then(r => { if (active) setUsage(r); }).catch(e => { if (active) setError(e.message); }); return () => { active = false; }; }, [attempt]);
  // Display-only meter width from server-reported allowance figures.
  const remainingShare = usage && usage.daily_limit > 0 ? Math.max(0, Math.min(100, (usage.remaining_allowance / usage.daily_limit) * 100)) : null;
  return <section className="sp-card mt-6 p-5 sm:p-6" aria-labelledby="usage-heading">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 id="usage-heading" className="flex items-center gap-2 text-lg font-bold"><Gauge className="h-5 w-5 text-teal-700" aria-hidden="true" />Research credit allowance</h2>
      <button className="sp-button sp-button--sm" onClick={() => { setError(""); setAttempt(a => a + 1); }}><RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />Refresh</button>
    </div>
    {error ? <p role="alert" className="sp-callout sp-callout--danger mt-4">{error}</p>
      : !usage ? <div role="status" aria-label="Loading allowance" className="mt-4 space-y-2"><div className="sp-skeleton h-6 w-64" /><div className="sp-skeleton h-2 w-full" /></div>
      : <>
        <p className="mt-4 flex flex-wrap items-baseline gap-x-2"><span className="sp-kpi-value">{usage.remaining_allowance}</span><span className="text-sm text-slate-600">of {usage.daily_limit} credits available today</span></p>
        {remainingShare != null && <div className="mt-3 h-2 overflow-hidden rounded-full bg-slate-100" role="meter" aria-label="Credits remaining today" aria-valuemin={0} aria-valuemax={usage.daily_limit} aria-valuenow={usage.remaining_allowance}><div className={`h-full rounded-full ${remainingShare < 20 ? "bg-amber-500" : "bg-teal-600"}`} style={{ width: `${remainingShare}%` }} /></div>}
        <p className="mt-2 text-sm text-slate-600"><span className="sp-pill sp-pill--neutral mr-2 tabular-nums">{usage.reserved_credits} reserved</span>{usage.note}</p>
        <details className="mt-4"><summary className="flex min-h-11 cursor-pointer items-center text-sm font-semibold">Recent provider reservations ({usage.reservations.length})</summary>{usage.reservations.length ? <div className="sp-table-wrap mt-3"><table className="sp-table"><thead><tr><th>Recorded (IST)</th><th className="num">Reserved</th><th className="num">Recorded charge</th><th>Outcome</th></tr></thead><tbody>{usage.reservations.map(r => <tr key={r.id}><td className="whitespace-nowrap">{new Date(r.created_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}</td><td className="num">{r.reserved_credits}</td><td className="num">{r.actual_known_credits ?? <span className="text-amber-900">Unconfirmed</span>}</td><td><span className="sp-pill sp-pill--neutral">{r.outcome.replaceAll("_", " ")}</span></td></tr>)}</tbody></table></div> : <p className="mt-3 text-sm text-slate-600">No provider dispatches recorded yet.</p>}</details>
      </>}
  </section>;
}
