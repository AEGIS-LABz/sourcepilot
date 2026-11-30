"use client";
import { useState } from "react";
import { Copy, Mail, MessageCircle } from "lucide-react";
import { updateActionDraft } from "@/lib/api";
import type { ActionDraft } from "@/types/procurement";

function cleanWhatsAppDigits(raw: string): string {
  const digits = raw.replace(/\D/g, "");
  if (digits.length === 10) return `91${digits}`;
  return digits;
}

export type DraftBuffer = { subject: string; body: string };
export function ActionDraftEditor({ projectId, draft, buffer, onChange, onSaved, disabled, onBusyChange, canApprove = false, initialEmail = "", initialPhone = "" }: {
  projectId: string; draft: ActionDraft; buffer?: DraftBuffer;
  onChange: (buffer: DraftBuffer) => void; onSaved: (draft: ActionDraft) => void;
  disabled?: boolean; onBusyChange: (busy: boolean) => void;
  canApprove?: boolean;
  initialEmail?: string;
  initialPhone?: string;
}) {
  const { subject, body } = buffer ?? { subject: draft.subject, body: draft.body_markdown };
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [recipientEmail, setRecipientEmail] = useState(initialEmail);
  const [whatsappPhone, setWhatsappPhone] = useState(initialPhone);
  const dirty = body !== draft.body_markdown || subject !== draft.subject;
  async function save(approved: boolean) {
    setBusy(true); onBusyChange(true); setMessage("");
    try {
      const saved = await updateActionDraft(projectId, draft.id, { subject, body_markdown: body, user_approved: approved, expected_revision: draft.revision });
      onSaved(saved); setMessage(approved ? "This draft revision is approved and saved." : "Draft saved for review.");
    } catch (e) { setMessage(e instanceof Error ? e.message : "Save failed. Your edits are retained."); }
    finally { setBusy(false); onBusyChange(false); }
  }
  const waDigits = cleanWhatsAppDigits(whatsappPhone);
  const mailtoHref = `mailto:${encodeURIComponent(recipientEmail.trim())}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  const whatsappText = `*${subject}*\n\n${body}`.slice(0, 1800);
  const whatsappHref = waDigits.length >= 10
    ? `https://wa.me/${waDigits}?text=${encodeURIComponent(whatsappText)}`
    : `https://wa.me/?text=${encodeURIComponent(whatsappText)}`;

  return <article className="rounded-2xl border border-slate-200 bg-white p-5">
    {draft.plan_id && <p className="mb-2 break-all text-xs text-slate-500">Draft revision {draft.revision ?? 1} · plan {draft.plan_id.slice(0, 8)} · inputs {draft.input_revision?.slice(0, 8) ?? "Legacy"}</p>}
    {draft.user_approved && draft.approved_at && <p className="mb-2 text-xs text-teal-800">Saved approval by {draft.approved_by ?? "buyer"} · {new Date(draft.approved_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST</p>}
    <div className="flex justify-between gap-3"><span className="text-xs font-semibold uppercase text-slate-500">{draft.draft_type.replaceAll("_", " ")}</span><span className={draft.user_approved && !dirty ? "text-xs font-semibold text-teal-700" : "text-xs font-semibold text-amber-800"}>{dirty ? "Unsaved edits · review required" : draft.user_approved ? "Approved saved revision" : "Awaiting approval"}</span></div>
    <p className="mt-2 break-all text-xs text-slate-500">Draft revision {draft.revision ?? "Legacy"} · Plan {draft.plan_id ?? "Not attached"}{draft.user_approved && draft.approved_at ? ` · Approved ${new Date(draft.approved_at).toLocaleString()} by ${draft.approved_by ?? "recorded buyer"}` : ""}</p>
    <label className="mt-3 block text-sm font-semibold" htmlFor={"subject-" + draft.id}>Subject</label><input className="sp-input" id={"subject-" + draft.id} value={subject} maxLength={400} disabled={busy || disabled} onChange={e => onChange({ subject: e.target.value, body })} />
    <label className="mt-3 block text-sm font-semibold" htmlFor={"body-" + draft.id}>Action draft</label><textarea className="sp-input min-h-64 text-sm leading-relaxed" id={"body-" + draft.id} value={body} maxLength={50000} disabled={busy || disabled} onChange={e => onChange({ subject, body: e.target.value })} />

    {/* Manual Buyer Handoff: Email, WhatsApp & Copy */}
    <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3.5 no-print">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">Direct Supplier Outreach (Opens Your App)</p>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        <div>
          <label className="block text-xs font-medium text-slate-700" htmlFor={"email-" + draft.id}>Supplier email (optional)</label>
          <input id={"email-" + draft.id} type="email" className="sp-input mt-1 min-h-9 text-xs" placeholder="sales@supplier.in" value={recipientEmail} onChange={e => setRecipientEmail(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-700" htmlFor={"wa-" + draft.id}>Supplier WhatsApp / phone (optional)</label>
          <input id={"wa-" + draft.id} type="tel" className="sp-input mt-1 min-h-9 text-xs" placeholder="+91 98XXXXXXXX" value={whatsappPhone} onChange={e => setWhatsappPhone(e.target.value)} />
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <a href={mailtoHref} className="sp-button sp-button--sm bg-white">
          <Mail className="h-3.5 w-3.5" aria-hidden="true" /> Open Email Draft
        </a>
        <a href={whatsappHref} target="_blank" rel="noopener noreferrer" className="sp-button sp-button--sm border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100">
          <MessageCircle className="h-3.5 w-3.5" aria-hidden="true" /> Send via WhatsApp
        </a>
        <button type="button" className="sp-button sp-button--sm bg-white" onClick={async () => {
          try { await navigator.clipboard.writeText(`${subject}\n\n${body}`); setMessage("Copied full message to clipboard."); }
          catch { setMessage("Clipboard access unavailable."); }
        }}>
          <Copy className="h-3.5 w-3.5" aria-hidden="true" /> Copy message
        </button>
      </div>
    </div>

    <div className="mt-3 flex flex-wrap items-center gap-4 no-print"><button className="sp-button" disabled={busy || disabled || !dirty && draft.user_approved || !body.trim() || !subject.trim()} onClick={() => save(false)}>Save Draft</button><label className="flex min-h-11 items-center gap-2 text-sm font-semibold" htmlFor={"approve-" + draft.id}><input id={"approve-" + draft.id} type="checkbox" checked={draft.user_approved && !dirty} disabled={!canApprove || busy || disabled || !body.trim() || !subject.trim()} onChange={e => save(e.target.checked)} />Approve Draft</label><p role="status" className="text-sm text-slate-600">{busy ? "Saving…" : message}</p></div>
    <p className="mt-2 text-xs text-slate-500">Edits stay in this workspace when you switch stages. Save before leaving, exporting or printing. Approval never sends an email or places an order automatically.</p>
  </article>;
}
