"use client";

import { useCallback, useEffect, useState } from "react";
import { API_BASE, formatINR } from "@/lib/api";
import type { ActionDraft, PurchasingPlan } from "@/types/procurement";

type OrderedLine = { offer_id: string; item_name: string; packs_to_buy: number; pack_size: number; units_received: number; line_subtotal_paise: number };
type RecordBase = { id: string; supplier_domain: string; created_at: string; parent_id?: string | null };
type Order = RecordBase & { payload: { plan_id: string; lines: OrderedLine[]; input_revision: string; exception_reason?: string | null; draft_snapshot: { subject: string; revision: number; approved_at?: string | null } }; received_quantities: Record<string, number> };
type Invoice = RecordBase & { payload: { invoice_number: string }; reconciliation: { status: string; cash_total_paise: number | null; items_delta_paise: number | null; issues: string[]; comparison_basis: string } };
type Observation = RecordBase & { payload: { reference: string; notes: string; source_url?: string | null; delivery_days?: number | null; quality_rating?: number | null } };
type Supplier = { supplier_domain: string; observation_count: number; quality_sample_count: number; average_quality_rating: string | null; delivery_sample_count: number; average_delivery_days: string | null; observations: Observation[] };
type History = { orders: Order[]; invoices: Invoice[]; suppliers: Supplier[] };

async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${API_BASE}/api/v1${path}`, { method: body === undefined ? "GET" : "POST", cache: "no-store", headers: body === undefined ? undefined : { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!response.ok) { let message = `Request failed (${response.status})`; try { const error = await response.json(); message = typeof error.detail === "string" ? error.detail : message; } catch {} throw new Error(message); }
  return response.json() as Promise<T>;
}

// Parse a human decimal amount exactly; financial calculations remain on the API.
function decimalHundredths(value: string): number | null {
  if (!value.trim()) return null;
  if (!/^\d+(\.\d{1,2})?$/.test(value.trim())) throw new Error("Use a positive number with up to two decimal places.");
  const [whole, fraction = ""] = value.trim().split(".");
  const amount = Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  if (!Number.isSafeInteger(amount)) throw new Error("Amount is too large.");
  return amount;
}

export function PurchasingHandoff({ projectId, plan, drafts, readOnly = false }: { projectId: string; plan: PurchasingPlan | null; drafts: ActionDraft[]; readOnly?: boolean }) {
  const [history, setHistory] = useState<History | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [draftId, setDraftId] = useState("");
  const [domain, setDomain] = useState("");
  const [exception, setException] = useState("");
  const load = useCallback(async () => { const data = await request<History>(`/projects/${projectId}/purchasing`); setHistory(data); }, [projectId]);
  useEffect(() => { let active = true; request<History>(`/projects/${projectId}/purchasing`).then(data => { if (active) setHistory(data); }).catch(e => { if (active) setError(e.message); }); return () => { active = false; }; }, [projectId]);
  const approved = drafts.filter(d => d.user_approved && d.plan_id === plan?.id && ["po_draft", "approval_summary"].includes(d.draft_type));
  const selectedDraft = approved.find(d => d.id === draftId)?.id ?? approved[0]?.id ?? "";
  const selectedDomain = plan?.supplier_summaries.find(s => s.supplier_domain === domain)?.supplier_domain ?? plan?.supplier_summaries[0]?.supplier_domain ?? "";
  async function create() {
    if (!plan) return;
    setBusy(true); setError(""); setMessage("");
    try { await request(`/projects/${projectId}/purchase-orders`, { plan_id: plan.id, draft_id: selectedDraft, supplier_domain: selectedDomain, exception_reason: exception.trim() || null }); await load(); setMessage("Manual handoff saved with the approved plan and draft revision. Nothing was sent to a supplier."); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not save handoff"); } finally { setBusy(false); }
  }
  return <section className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5">
    <div><h2 className="text-lg font-bold">Purchasing handoff &amp; receiving</h2><p className="mt-1 text-sm text-slate-600">Pin the approved supplier checklist, then record received quantities and reconcile actual invoices. Handoffs remain manual.</p></div>
    {error && <p role="alert" className="text-sm text-red-700">{error} <button className="underline" onClick={() => { setError(""); void load().catch(e => setError(e.message)); }}>Retry loading history</button></p>}
    {message && <p role="status" className="text-sm text-teal-800">{message}</p>}
    {!readOnly && <div className="grid gap-4 rounded-xl bg-slate-50 p-4 sm:grid-cols-2">
      <div><label htmlFor={`po-draft-${projectId}`} className="text-sm font-semibold">Approved PO draft / summary</label><select className="sp-input" id={`po-draft-${projectId}`} value={selectedDraft} onChange={e => setDraftId(e.target.value)} disabled={busy}><option value="">Choose an approved draft</option>{approved.map(d => <option key={d.id} value={d.id}>{d.subject} · revision {d.revision ?? 1}</option>)}</select></div>
      <div><label htmlFor={`po-supplier-${projectId}`} className="text-sm font-semibold">Supplier in the selected plan</label><select className="sp-input" id={`po-supplier-${projectId}`} value={selectedDomain} onChange={e => setDomain(e.target.value)} disabled={busy}><option value="">Choose supplier</option>{plan?.supplier_summaries.map(s => <option key={s.supplier_domain} value={s.supplier_domain}>{s.supplier_name}</option>)}</select></div>
      <div className="sm:col-span-2"><label htmlFor={`po-exception-${projectId}`} className="text-sm font-semibold">Exception reason, if the plan has unresolved conditions</label><input className="sp-input" id={`po-exception-${projectId}`} value={exception} maxLength={2000} onChange={e => setException(e.target.value)} disabled={busy} /><p className="mt-1 text-xs text-slate-500">Describe the accepted budget, evidence or coverage exception. A conditional handoff requires at least 10 characters.</p></div>
      <div className="sm:col-span-2"><button type="button" className="sp-button bg-teal-700 text-white" disabled={busy || !selectedDraft || !selectedDomain} onClick={create}>{busy ? "Saving…" : "Create supplier handoff"}</button>{!approved.length && <p className="mt-2 text-sm text-amber-800">Approve a PO draft or approval summary for this selected plan first.</p>}</div>
    </div>}
    {!history ? <p role="status" className="text-sm text-slate-500">{error ? "History could not be loaded." : "Loading purchasing history…"}</p> : <>
      {!history.orders.length && <p className="text-sm text-slate-500">No supplier handoffs recorded yet.</p>}
      {history.orders.map(order => <OrderRecord key={order.id} projectId={projectId} order={order} invoices={history.invoices.filter(i => i.parent_id === order.id)} onSaved={load} readOnly={readOnly} />)}
      <SupplierObservations projectId={projectId} suppliers={history.suppliers} onSaved={load} readOnly={readOnly} />
    </>}
  </section>;
}

function OrderRecord({ projectId, order, invoices, onSaved, readOnly }: { projectId: string; order: Order; invoices: Invoice[]; onSaved: () => Promise<void>; readOnly: boolean }) {
  const [reference, setReference] = useState(""); const [quantities, setQuantities] = useState<Record<string, string>>({}); const [exception, setException] = useState("");
  const [invoiceNumber, setInvoiceNumber] = useState(""); const [invoiceLines, setInvoiceLines] = useState<Record<string, { packs: string; price: string; tax: string; rate: string }>>({}); const [shipping, setShipping] = useState("");
  const [busy, setBusy] = useState(false); const [feedback, setFeedback] = useState(""); const [error, setError] = useState(false);
  async function save(kind: "receipts" | "invoices") {
    setBusy(true); setFeedback(""); setError(false);
    try {
      const body = kind === "receipts" ? { reference, quantities: Object.fromEntries(Object.entries(quantities).filter(([, value]) => value !== "" && Number(value) > 0).map(([key, value]) => [key, Number(value)])), exception_reason: exception.trim() || null } : {
        invoice_number: invoiceNumber, shipping_paise: decimalHundredths(shipping), lines: order.payload.lines.flatMap(line => { const input = invoiceLines[line.offer_id]; return input?.packs ? [{ offer_id: line.offer_id, packs: Number(input.packs), unit_pack_price_paise: decimalHundredths(input.price), tax_inclusive: input.tax === "" ? null : input.tax === "inclusive", gst_rate_bps: decimalHundredths(input.rate) }] : []; }),
      };
      await request(`/projects/${projectId}/purchase-orders/${order.id}/${kind}`, body); await onSaved(); setFeedback(kind === "receipts" ? "Receipt recorded." : "Invoice recorded. Review the reconciliation below.");
      if (kind === "receipts") { setReference(""); setQuantities({}); setException(""); } else { setInvoiceNumber(""); setInvoiceLines({}); setShipping(""); }
    } catch (e) { setError(true); setFeedback(e instanceof Error ? e.message : "Save failed"); } finally { setBusy(false); }
  }
  function changeLine(offerId: string, key: "packs" | "price" | "tax" | "rate", value: string) { setInvoiceLines(previous => ({ ...previous, [offerId]: { ...(previous[offerId] ?? { packs: "", price: "", tax: "", rate: "" }), [key]: value } })); }
  return <article className="rounded-xl border border-slate-200 p-4">
    <h3 className="font-bold">{order.supplier_domain} · manual handoff</h3><p className="mt-1 text-xs text-slate-500">{new Date(order.created_at).toLocaleString("en-IN")} · approved draft revision {order.payload.draft_snapshot.revision}</p>{order.payload.exception_reason && <p className="mt-2 text-sm text-amber-800">Accepted exception: {order.payload.exception_reason}</p>}
    <div className="sp-table-wrap mt-3"><table className="sp-table"><thead><tr><th>Item</th><th>Ordered units</th><th>Received units</th><th>Planned amount</th></tr></thead><tbody>{order.payload.lines.map(line => <tr key={line.offer_id}><td>{line.item_name}</td><td>{line.units_received} ({line.packs_to_buy} × {line.pack_size})</td><td>{order.received_quantities[line.offer_id] ?? 0}</td><td>{formatINR(line.line_subtotal_paise)}</td></tr>)}</tbody></table></div>
    {!readOnly && <details className="mt-4"><summary className="cursor-pointer py-2 text-sm font-semibold">Record a receipt or invoice</summary><fieldset className="mt-3 space-y-3 rounded-xl bg-slate-50 p-4" disabled={busy}><legend className="px-2 text-sm font-bold">Receipt quantities</legend><label className="block text-sm" htmlFor={`receipt-reference-${order.id}`}>Goods receipt / delivery reference<input className="sp-input" id={`receipt-reference-${order.id}`} value={reference} maxLength={100} onChange={e => setReference(e.target.value)} /></label>{order.payload.lines.map(line => <label key={line.offer_id} className="block text-sm" htmlFor={`receipt-${order.id}-${line.offer_id}`}>{line.item_name} · units received now<input className="sp-input" type="number" min={0} max={1000000} step={1} id={`receipt-${order.id}-${line.offer_id}`} value={quantities[line.offer_id] ?? ""} onChange={e => setQuantities(previous => ({ ...previous, [line.offer_id]: e.target.value }))} /></label>)}<label className="block text-sm" htmlFor={`receipt-exception-${order.id}`}>Excess-receipt exception reason, if applicable<input className="sp-input" id={`receipt-exception-${order.id}`} value={exception} maxLength={2000} onChange={e => setException(e.target.value)} /></label><button type="button" className="sp-button" disabled={!reference.trim()} onClick={() => save("receipts")}>Save receipt</button></fieldset>
      <fieldset className="mt-4 space-y-3 rounded-xl border border-slate-200 p-4" disabled={busy}><legend className="px-2 text-sm font-bold">Invoice reconciliation</legend><label className="block text-sm" htmlFor={`invoice-number-${order.id}`}>Invoice number<input className="sp-input" id={`invoice-number-${order.id}`} value={invoiceNumber} maxLength={100} onChange={e => setInvoiceNumber(e.target.value)} /></label><p className="text-xs text-slate-500">Enter actual invoice figures. Leave missing prices, GST or shipping blank; they remain unknown.</p>{order.payload.lines.map(line => <div key={line.offer_id} className="rounded-lg bg-slate-50 p-3"><p className="text-sm font-semibold">{line.item_name} · pack of {line.pack_size}</p><div className="mt-2 grid gap-3 sm:grid-cols-2">{([ ["packs", "Billed packs", "number"], ["price", "Price per pack (INR)", "text"], ["rate", "GST rate (%)", "text"] ] as const).map(([key, label, type]) => <label className="text-sm" key={key} htmlFor={`invoice-${order.id}-${line.offer_id}-${key}`}>{label}<input className="sp-input" id={`invoice-${order.id}-${line.offer_id}-${key}`} type={type} inputMode={key === "packs" ? "numeric" : "decimal"} min={key === "packs" ? 1 : undefined} max={key === "packs" ? 1000000 : undefined} step={key === "packs" ? 1 : undefined} value={invoiceLines[line.offer_id]?.[key] ?? ""} onChange={e => changeLine(line.offer_id, key, e.target.value)} /></label>)}<label className="text-sm" htmlFor={`invoice-tax-${order.id}-${line.offer_id}`}>Tax display<select className="sp-input" id={`invoice-tax-${order.id}-${line.offer_id}`} value={invoiceLines[line.offer_id]?.tax ?? ""} onChange={e => changeLine(line.offer_id, "tax", e.target.value)}><option value="">Unknown</option><option value="inclusive">Price includes GST</option><option value="exclusive">GST added separately</option></select></label></div></div>)}<label className="block text-sm" htmlFor={`invoice-shipping-${order.id}`}>Actual shipping, including tax (INR)<input className="sp-input" inputMode="decimal" id={`invoice-shipping-${order.id}`} value={shipping} onChange={e => setShipping(e.target.value)} /></label><button type="button" className="sp-button" disabled={!invoiceNumber.trim()} onClick={() => save("invoices")}>Record &amp; reconcile invoice</button></fieldset>
    </details>}
    {feedback && <p className={`mt-3 text-sm ${error ? "text-red-700" : "text-teal-800"}`} role={error ? "alert" : "status"}>{feedback}</p>}
    {invoices.map(invoice => <div key={invoice.id} className="mt-3 rounded-lg bg-slate-50 p-3 text-sm"><p className="font-semibold">{invoice.payload.invoice_number} · {invoice.reconciliation.status === "matched" ? "Matched recorded receipt and price" : "Needs review"}</p><p>Cash total: {formatINR(invoice.reconciliation.cash_total_paise)} · item difference: {formatINR(invoice.reconciliation.items_delta_paise)} ({invoice.reconciliation.comparison_basis === "net_of_itc" ? "net of ITC" : "gross cash"})</p>{invoice.reconciliation.issues.length > 0 && <ul className="mt-2 list-disc pl-5 text-amber-900">{invoice.reconciliation.issues.map(issue => <li key={issue}>{issue}</li>)}</ul>}<p className="mt-2 text-xs text-slate-500">Receipt comparison is pinned to the records available when this invoice was entered.</p></div>)}
  </article>;
}

function SupplierObservations({ projectId, suppliers, onSaved, readOnly }: { projectId: string; suppliers: Supplier[]; onSaved: () => Promise<void>; readOnly: boolean }) {
  const [domain, setDomain] = useState(""); const [reference, setReference] = useState(""); const [url, setUrl] = useState(""); const [days, setDays] = useState(""); const [rating, setRating] = useState(""); const [notes, setNotes] = useState(""); const [busy, setBusy] = useState(false); const [feedback, setFeedback] = useState("");
  async function save() { setBusy(true); setFeedback(""); try { await request(`/projects/${projectId}/supplier-observations`, { supplier_domain: domain.trim(), reference: reference.trim(), source_url: url.trim() || null, delivery_days: days === "" ? null : Number(days), quality_rating: rating === "" ? null : Number(rating), notes: notes.trim() }); await onSaved(); setFeedback("Observation recorded with its source reference."); setReference(""); setNotes(""); } catch (e) { setFeedback(e instanceof Error ? e.message : "Could not save observation"); } finally { setBusy(false); } }
  return <div className="border-t border-slate-200 pt-5"><h3 className="font-bold">Supplier performance history</h3><p className="mt-1 text-sm text-slate-600">Only buyer-recorded delivery and quality observations in this project count toward these summaries.</p>{!suppliers.length && <p className="mt-3 text-sm text-slate-500">No supplier observations recorded.</p>}{suppliers.map(supplier => <details key={supplier.supplier_domain} className="mt-3 rounded-lg border border-slate-200 p-3"><summary className="cursor-pointer text-sm font-semibold">{supplier.supplier_domain} · {supplier.observation_count} observations</summary><p className="mt-2 text-sm">Quality: {supplier.average_quality_rating ?? "Unknown"}/5 ({supplier.quality_sample_count} samples) · delivery: {supplier.average_delivery_days ?? "Unknown"} days ({supplier.delivery_sample_count} samples)</p><ul className="mt-2 space-y-2 text-sm">{supplier.observations.map(observation => <li key={observation.id}><b>{observation.payload.reference}</b>: {observation.payload.notes}{observation.payload.source_url && <> · <a className="text-teal-700 underline" target="_blank" rel="noreferrer" href={observation.payload.source_url}>Source</a></>}</li>)}</ul></details>)}{!readOnly && <details className="mt-3"><summary className="cursor-pointer py-2 text-sm font-semibold">Add an observed supplier outcome</summary><fieldset disabled={busy} className="mt-2 grid gap-3 rounded-xl bg-slate-50 p-4 sm:grid-cols-2">{([ ["domain", "Supplier domain", domain, setDomain], ["reference", "Delivery / inspection reference", reference, setReference], ["url", "Source URL (optional)", url, setUrl], ["days", "Actual delivery days (optional)", days, setDays] ] as const).map(([key, label, value, setter]) => <label key={key} className="text-sm" htmlFor={`observation-${projectId}-${key}`}>{label}<input className="sp-input" id={`observation-${projectId}-${key}`} type={key === "days" ? "number" : key === "url" ? "url" : "text"} min={key === "days" ? 0 : undefined} step={key === "days" ? 1 : undefined} value={value} onChange={e => setter(e.target.value)} /></label>)}<label className="text-sm" htmlFor={`observation-rating-${projectId}`}>Observed quality rating<select className="sp-input" id={`observation-rating-${projectId}`} value={rating} onChange={e => setRating(e.target.value)}><option value="">Not recorded</option>{[1, 2, 3, 4, 5].map(value => <option key={value} value={value}>{value} / 5</option>)}</select></label><label className="text-sm sm:col-span-2" htmlFor={`observation-notes-${projectId}`}>What was observed?<input className="sp-input" id={`observation-notes-${projectId}`} value={notes} maxLength={3000} onChange={e => setNotes(e.target.value)} /></label><button type="button" className="sp-button" disabled={!domain.trim() || !reference.trim() || notes.trim().length < 5 || (!days && !rating)} onClick={save}>Record observation</button></fieldset></details>}{feedback && <p role="status" className="mt-2 text-sm text-slate-700">{feedback}</p>}</div>;
}
