"use client";
import { useState, type FormEvent } from "react";
import { API_BASE, formatINR } from "@/lib/api";
import type { FieldEvidence, RequirementSpec } from "@/types/procurement";

type Observation = { id: string; requirement_id: string; supplier_domain: string; offer_url: string; title: string;
  pack_price_paise: number | null; pack_size: number; tax_inclusive: boolean | null; stock_status: string; observed_at: string; field_evidence: FieldEvidence[] };
type Watch = { id: string; requirement_id: string; supplier_domain: string | null; unit_price_below_paise: number | null; notify_in_stock: boolean; enabled: boolean };
type Notice = { id: string; events: string[]; observation: Observation; note: string; created_at: string };
const timestamp = (value: string) => new Date(value).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) + " IST";
async function request(path: string, init?: RequestInit) {
  const response = await fetch(`${API_BASE}/api/v1/${path}`, { cache: "no-store", ...init });
  if (!response.ok) throw new Error("Source history is unavailable. Check your connection and project access, then retry.");
  return response.json();
}
export function SourceHistory({ projectId, requirements }: { projectId: string; requirements: RequirementSpec[] }) {
  const [observations, setObservations] = useState<Observation[]>([]);
  const [watches, setWatches] = useState<Watch[]>([]);
  const [notifications, setNotifications] = useState<Notice[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [readAt, setReadAt] = useState(0);
  const [requirementId, setRequirementId] = useState(requirements[0]?.id ?? "");
  const [domain, setDomain] = useState("");
  const [threshold, setThreshold] = useState("");
  const [stock, setStock] = useState(false);
  const [consent, setConsent] = useState(false);
  async function load() {
    setBusy(true); setError("");
    try {
      const [history, rules] = await Promise.all([request(`projects/${projectId}/observations`), request(`projects/${projectId}/watches`)]);
      setObservations(history.observations); setWatches(rules.watches); setNotifications(rules.notifications); setLoaded(true); setReadAt(history.as_of ? Date.parse(history.as_of) : 0);
    } catch (error) { setError(error instanceof Error ? error.message : "History unavailable"); }
    finally { setBusy(false); }
  }
  async function add(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      if (!consent) throw new Error("Choose the opt-in checkbox before adding a watch.");
      if (threshold && !/^\d+(\.\d{1,2})?$/.test(threshold)) throw new Error("Use an INR threshold with up to two decimal places.");
      const [whole, fraction = ""] = threshold.split(".");
      const paise = threshold ? Number(whole) * 100 + Number(fraction.padEnd(2, "0")) : null;
      if (paise != null && (!Number.isSafeInteger(paise) || paise > 1e12)) throw new Error("Choose a smaller price threshold.");
      if (paise == null && !stock) throw new Error("Choose a price threshold or a stock notification.");
      await request(`projects/${projectId}/watches`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ requirement_id: requirementId, supplier_domain: domain.trim().toLowerCase() || null,
          unit_price_below_paise: paise, notify_in_stock: stock, consent: true, credit_cap: 0 }) });
      setConsent(false); setMessage("Watch saved. It checks subsequent saved research; no automatic research or email was scheduled."); await load();
    } catch (error) { setError(error instanceof Error ? error.message : "Could not save watch"); }
    finally { setBusy(false); }
  }
  async function change(watch: Watch, remove = false) {
    setBusy(true); setError("");
    try {
      await request(`projects/${projectId}/watches/${watch.id}`, remove ? { method: "DELETE" } : {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !watch.enabled }) });
      setMessage(remove ? "Watch and its notifications removed. Source observations remain in history." : "Watch updated."); await load();
    } catch (error) { setError(error instanceof Error ? error.message : "Could not update watch"); }
    finally { setBusy(false); }
  }
  function age(value: string) {
    if (!readAt) return "Age unavailable";
    if (Date.parse(value) - readAt > 300000) return "Future timestamp · verify source";
    const hours = Math.max(0, Math.floor((readAt - Date.parse(value)) / 3600000));
    return hours < 1 ? "Under 1 hour old" : hours < 48 ? `${hours} hours old` : `${Math.floor(hours / 24)} days old`;
  }
  return <details className="rounded-xl border border-slate-200 bg-white p-5 no-print" onToggle={event => { if (event.currentTarget.open && !loaded && !busy) void load(); }}>
    <summary className="cursor-pointer text-base font-bold">Source history &amp; opt-in watches</summary>
    <p className="mt-3 text-sm text-slate-600">Review real observations saved by research. Demo snapshots are excluded. Watches only check new saved observations and cost <strong>0 credits</strong>; they do not automatically refresh suppliers, send emails or place orders.</p>
    <button className="sp-button mt-3" type="button" disabled={busy} onClick={load}>Refresh saved history</button>
    {error && <p role="alert" className="mt-3 text-sm text-red-800">{error}{loaded ? " Previous loaded records remain below." : ""}</p>}
    <p role="status" className="mt-3 text-sm text-teal-800">{busy ? "Loading saved records…" : message}</p>
    <form className="mt-4 grid gap-3 rounded-xl bg-slate-50 p-4 sm:grid-cols-2" onSubmit={add}>
      <div><label htmlFor="watch-requirement" className="text-sm font-semibold">Requirement</label><select id="watch-requirement" className="sp-input" value={requirementId} disabled={busy} onChange={event => setRequirementId(event.target.value)}>{requirements.map(row => <option value={row.id} key={row.id}>{row.item_name}</option>)}</select></div>
      <div><label htmlFor="watch-domain" className="text-sm font-semibold">Supplier domain (optional)</label><input id="watch-domain" className="sp-input" value={domain} disabled={busy} pattern="[a-zA-Z0-9.-]+" placeholder="example.in" onChange={event => setDomain(event.target.value)} /></div>
      <div><label htmlFor="watch-threshold" className="text-sm font-semibold">Listed unit price at or below (INR)</label><input id="watch-threshold" className="sp-input" inputMode="decimal" value={threshold} disabled={busy} placeholder="Optional" onChange={event => setThreshold(event.target.value)} /><p className="mt-1 text-xs text-slate-500">As listed by the source; tax and shipping need separate confirmation. Pack sizes are accounted for.</p></div>
      <label htmlFor="watch-stock" className="flex min-h-11 items-center gap-2 text-sm"><input id="watch-stock" type="checkbox" checked={stock} disabled={busy} onChange={event => setStock(event.target.checked)} />Notify when observed in stock</label>
      <label htmlFor="watch-consent" className="flex items-start gap-2 text-sm sm:col-span-2"><input id="watch-consent" type="checkbox" className="mt-1" checked={consent} disabled={busy} onChange={event => setConsent(event.target.checked)} />I want in-workspace alerts from future saved research, with no automatic paid refresh.</label>
      <button className="sp-button w-fit bg-teal-700 text-white" disabled={busy || !consent || !requirementId}>Add watch · 0 credits</button>
    </form>
    {loaded && <>
      <h3 className="mt-5 font-semibold">Your watches</h3>
      {!watches.length ? <p className="mt-2 text-sm text-slate-500">No watches enabled for your account on this project.</p> : <ul className="mt-3 space-y-3">{watches.map(watch => <li className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 text-sm" key={watch.id}><span>{requirements.find(row => row.id === watch.requirement_id)?.item_name ?? "Earlier requirement"} · {watch.supplier_domain ?? "All suppliers"}{watch.unit_price_below_paise != null ? ` · Unit threshold ${formatINR(watch.unit_price_below_paise)}` : ""}{watch.notify_in_stock ? " · Stock notification" : ""} · {watch.enabled ? "Enabled" : "Paused"}</span><div className="flex gap-2"><button type="button" className="sp-button" disabled={busy} onClick={() => change(watch)}>{watch.enabled ? "Pause" : "Enable"}</button><button type="button" className="sp-button" disabled={busy} onClick={() => change(watch, true)}>Remove watch</button></div></li>)}</ul>}
      <h3 className="mt-5 font-semibold">Observed changes</h3>
      {!notifications.length ? <p className="mt-2 text-sm text-slate-500">No matching changes have been recorded since watching.</p> : <ul className="mt-3 space-y-3">{notifications.map(notice => <li key={notice.id} className="rounded-lg border border-teal-200 bg-teal-50 p-3 text-sm"><p className="font-semibold">{notice.events.map(event => event.replaceAll("_", " ")).join(" · ")}</p><a className="mt-1 inline-block font-semibold text-teal-900 underline" href={notice.observation.offer_url} target="_blank" rel="noopener noreferrer">{notice.observation.supplier_domain}</a><p>Pack price {formatINR(notice.observation.pack_price_paise)} · {notice.observation.pack_size} units per pack · {timestamp(notice.observation.observed_at)}</p><p className="mt-1 text-xs text-slate-600">{notice.note}</p></li>)}</ul>}
      <h3 className="mt-5 font-semibold">Latest source observations</h3>
      {!observations.length ? <p className="mt-2 text-sm text-slate-500">No real-source history has been saved yet. Run research explicitly when ready; demo fixtures are not market history.</p> : <div className="sp-table-wrap mt-3" role="region" tabIndex={0} aria-label="Saved price and stock history"><table className="sp-table"><thead><tr><th>Item / source</th><th>Observed pack price</th><th>Stock</th><th>Source age at refresh</th><th>Evidence</th></tr></thead><tbody>{observations.map(row => <tr key={row.id}><td><p>{row.title}</p><a href={row.offer_url} target="_blank" rel="noopener noreferrer" className="text-teal-900 underline">{row.supplier_domain}</a></td><td>{formatINR(row.pack_price_paise)}<p className="text-xs text-slate-500">{row.pack_size} units/pack · {row.tax_inclusive === null ? "Tax unknown" : row.tax_inclusive ? "Tax included" : "Tax extra"}</p></td><td>{row.stock_status.replaceAll("_", " ")}</td><td>{age(row.observed_at)}<p className="text-xs text-slate-500">{timestamp(row.observed_at)}</p></td><td><details><summary className="cursor-pointer text-sm text-teal-900">{row.field_evidence.length} source fields</summary><ul className="mt-2 space-y-2 text-xs">{row.field_evidence.map((field, index) => <li key={index}><strong>{field.field_name} · {field.verification_status}</strong><p>{field.supporting_snippet ?? "No supporting snippet recorded"}</p><a className="underline" href={field.source_url} target="_blank" rel="noopener noreferrer">{field.source_domain}</a><p>{field.extraction_method} · {timestamp(field.retrieved_at)}</p></li>)}</ul></details></td></tr>)}</tbody></table></div>}
    </>}
  </details>;
}
