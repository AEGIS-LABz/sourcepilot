"use client";

import { useEffect, useRef } from "react";
import { ExternalLink, X } from "lucide-react";
import type { FieldEvidence, NormalizedOffer, ProductMatchResult } from "@/types/procurement";
import { formatINR } from "@/lib/api";
import { MatchStatusBadge, StockBadge, formatAttr } from "@/components/workspace/StatusBadges";
import { ProofThumbnails, type ProofImage } from "@/components/workspace/UpcomingCapabilities";

const verificationPill: Record<FieldEvidence["verification_status"], string> = {
  confirmed: "sp-pill--ok",
  corroborated: "sp-pill--ok",
  user_provided: "sp-pill--brand",
  estimated: "sp-pill--warn",
  outdated: "sp-pill--warn",
  unknown: "sp-pill--warn",
  conflicting: "sp-pill--danger",
};

export function EvidenceDialog({
  offer,
  match,
  onClose,
  field,
  proofs,
}: {
  offer: NormalizedOffer | null;
  match: ProductMatchResult | null;
  onClose: () => void;
  field?: FieldEvidence["field_name"];
  /** Optional captured screenshots for this offer (e.g. from a visual proof pack). */
  proofs?: ProofImage[];
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (offer) {
      if (!dlg.open) dlg.showModal();
    } else if (dlg.open) {
      dlg.close();
    }
    if (field) requestAnimationFrame(() => dlg.querySelector<HTMLElement>(`[data-field="${field}"]`)?.focus());
  }, [offer, field]);

  return (
    <dialog
      ref={ref}
      aria-labelledby="evidence-dialog-title"
      onClose={onClose}
      className="m-auto w-[min(760px,94vw)] rounded-2xl border border-slate-200 bg-white p-0 shadow-2xl"
    >
      {offer && (
        <div className="flex max-h-[85vh] flex-col">
          <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4 sm:px-6">
            <div className="min-w-0">
              <p className="sp-eyebrow">{field ? "Field evidence" : "Evidence & provenance"}</p>
              <h1 id="evidence-dialog-title" className="mt-1 text-lg font-bold capitalize leading-snug text-slate-900">
                {field ? `${field.replaceAll("_", " ")} evidence` : offer.supplier_name}
              </h1>
              <p className="mt-0.5 text-xs text-slate-600">
                {offer.supplier_name} · {offer.raw_title}
              </p>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close evidence dialog"
              className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-100"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <div className="space-y-4 overflow-y-auto p-5 sm:p-6">
            {offer.is_demo_cached && (
              <p className="sp-callout sp-callout--warn text-xs font-medium">
                Explicitly labelled offline demonstration snapshot (<code>demo_snapshot</code>). It does not count as live verification.
              </p>
            )}

            <dl className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs sm:grid-cols-4">
              <div>
                <dt className="text-slate-500">Gross pack price</dt>
                <dd className="mt-0.5 text-sm font-bold tabular-nums text-slate-900">{formatINR(offer.gross_unit_pack_price_paise ?? offer.unit_pack_price_paise)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Pack size / MOQ</dt>
                <dd className="mt-0.5 text-sm font-bold text-slate-900">{offer.pack_size} u · MOQ {offer.moq_packs}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Stock</dt>
                <dd className="mt-1"><StockBadge status={offer.stock_status} /></dd>
              </div>
              <div>
                <dt className="text-slate-500">Match gate</dt>
                <dd className="mt-1"><MatchStatusBadge status={match?.match_status ?? "unknown"} approved={!!match?.user_override_approved && match.match_status === "potential_alternative"} /></dd>
              </div>
            </dl>

            {match && (
              <section className={`rounded-xl border p-4 text-xs ${match.match_status === "incompatible" ? "border-red-200 bg-red-50/60" : "border-slate-200"}`}>
                <h2 className="font-semibold text-slate-900">Identity gate verdict</h2>
                <p className="mt-1 text-slate-700">{match.decision_reason}</p>
                {(match.conflicting_attributes.length > 0 || match.matching_attributes.length > 0) && <table className="mt-3 w-full">
                  <thead><tr className="text-left text-[11px] uppercase tracking-wide text-slate-500"><th className="pb-1 font-semibold">Attribute</th><th className="pb-1 font-semibold">Required</th><th className="pb-1 font-semibold">Found</th><th className="pb-1 font-semibold"><span className="sr-only">Result</span></th></tr></thead>
                  <tbody>
                    {match.conflicting_attributes.map(attr => <tr key={"c-" + attr.attr} className="border-t border-slate-100"><td className="py-1.5 pr-2 font-semibold">{attr.attr.replaceAll("_", " ")}</td><td className="py-1.5 pr-2">{formatAttr(attr.required)}</td><td className="py-1.5 pr-2 font-semibold text-red-700">{formatAttr(attr.found)}</td><td className="py-1.5"><span className={`sp-pill ${attr.severity === "hard" ? "sp-pill--danger" : "sp-pill--warn"}`}>{attr.severity === "hard" ? "Hard conflict" : "Soft conflict"}</span></td></tr>)}
                    {match.matching_attributes.map(attr => <tr key={"m-" + attr.attr} className="border-t border-slate-100"><td className="py-1.5 pr-2 font-semibold">{attr.attr.replaceAll("_", " ")}</td><td className="py-1.5 pr-2">{formatAttr(attr.required)}</td><td className="py-1.5 pr-2 text-emerald-800">{formatAttr(attr.found)}</td><td className="py-1.5"><span className="sp-pill sp-pill--ok">Match</span></td></tr>)}
                  </tbody>
                </table>}
                {match.missing_attributes.length > 0 && <p className="mt-2 text-amber-900">Missing on listing: {match.missing_attributes.join(", ")}</p>}
              </section>
            )}

            <ProofThumbnails proofs={proofs} />

            <section className="space-y-2.5" aria-labelledby="tracked-evidence-title">
              <h2 id="tracked-evidence-title" className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Tracked field evidence ({offer.evidence.length})
              </h2>
              {!offer.evidence.length && <p className="sp-callout sp-callout--warn">No source evidence is recorded for this offer. Its values should not be treated as verified.</p>}
              {field && !offer.evidence.some(ev => ev.field_name === field) && <p className="sp-callout sp-callout--warn">No recorded evidence for {field.replaceAll("_", " ")}. Ask the supplier to confirm it.</p>}
              {[...offer.evidence].sort((a, b) => Number(b.field_name === field) - Number(a.field_name === field)).map((ev, idx) => (
                <div key={idx} data-field={ev.field_name} tabIndex={-1} className={`rounded-xl border p-3.5 text-sm ${ev.field_name === field ? "border-teal-500 bg-teal-50/60 ring-2 ring-teal-500/20" : "border-slate-200"}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold uppercase tracking-wide text-slate-800">{ev.field_name.replaceAll("_", " ")}</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="sp-pill sp-pill--neutral font-mono font-medium">{ev.extraction_method}</span>
                      <span className={`sp-pill ${verificationPill[ev.verification_status] ?? "sp-pill--neutral"}`}>{ev.verification_status.replaceAll("_", " ")}</span>
                    </div>
                  </div>
                  <p className="mt-1.5 font-semibold text-slate-900">
                    {ev.extracted_value ?? <span className="text-amber-900">Unknown</span>}
                  </p>
                  {ev.supporting_snippet && <blockquote className="mt-1.5 border-l-2 border-slate-200 pl-3 text-xs leading-relaxed text-slate-600">{ev.supporting_snippet}</blockquote>}
                  {ev.conflict_detail && <p className="mt-1.5 text-xs font-medium text-red-800">{ev.conflict_detail}</p>}
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                    <a href={ev.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-8 items-center gap-1 font-medium text-teal-800 hover:underline">
                      {ev.source_domain} <ExternalLink className="h-3 w-3" aria-hidden="true" /><span className="sr-only">(opens in a new tab)</span>
                    </a>
                    <span>Retrieved {new Date(ev.retrieved_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST</span>
                  </div>
                </div>
              ))}
            </section>
          </div>
        </div>
      )}
    </dialog>
  );
}
