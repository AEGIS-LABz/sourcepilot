"use client";
import { useState } from "react";
import { ExternalLink, MapPin, Star } from "lucide-react";
import {
  captureScreenshot,
  findLocalSuppliers,
  getLocalSupplierDetails,
  type LocalSupplier,
  type LocalSupplierDetails,
} from "@/lib/api";
import type { NormalizedOffer } from "@/types/procurement";

export function ResearchUtilities({ projectId, offers }: { projectId: string; offers: NormalizedOffer[] }) {
  const [query, setQuery] = useState("");
  const [offerId, setOfferId] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<LocalSupplier[] | null>(null);
  const [selectedDetails, setSelectedDetails] = useState<LocalSupplierDetails | null>(null);
  const [message, setMessage] = useState("");

  async function run(kind: "maps" | "screenshot") {
    setBusy(true);
    setMessage("");
    try {
      if (kind === "maps") {
        setResults(null);
        setSelectedDetails(null);
        const data = await findLocalSuppliers(query);
        setResults(data.suppliers);
        setMessage(`${data.suppliers.length} distributor listings · ${data.credits_consumed} credits consumed. Listings require offline verification.`);
      } else {
        const blob = await captureScreenshot(projectId, offerId);
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `sourcepilot-${offerId}-evidence.png`;
        anchor.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        setMessage("Visual proof downloaded · 5 credits. Product evidence remains unchanged.");
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy(false);
      setConfirmed(false);
    }
  }

  async function inspectSupplier(supplier: LocalSupplier) {
    if (!supplier.data_id && !supplier.place_id) return;
    setBusy(true);
    setMessage("");
    try {
      const details = await getLocalSupplierDetails({
        data_id: supplier.data_id,
        place_id: supplier.place_id,
        include_reviews: !!supplier.data_id,
      });
      setSelectedDetails(details);
      setMessage(`Loaded Google Maps Places & Reviews (${details.credits_consumed} credits).`);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not load place details.");
    } finally {
      setBusy(false);
      setConfirmed(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 no-print">
      <h2 className="font-bold">On-demand evidence &amp; local RFQs</h2>
      <p className="mt-1 text-sm text-amber-900">
        Maps search &amp; screenshots cost 5 Scrapingdog credits; Places + Reviews inspection costs 5–15 credits. Requires a configured API key.
      </p>
      <div className="mt-4 grid gap-5 md:grid-cols-2">
        <div>
          <label className="text-xs font-semibold" htmlFor="local-query">
            Distributor category and city
          </label>
          <input
            className="sp-input"
            id="local-query"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Electronics distributors in Jaipur"
          />
          <button
            className="sp-button mt-2"
            disabled={busy || !confirmed || query.trim().length < 3}
            onClick={() => run("maps")}
          >
            Find Local Suppliers · 5 credits
          </button>
        </div>
        <div>
          <label className="text-xs font-semibold" htmlFor="screenshot-offer">
            Offer for visual proof
          </label>
          <select
            id="screenshot-offer"
            className="sp-input"
            value={offerId}
            onChange={(e) => setOfferId(e.target.value)}
          >
            <option value="">Choose a supplier offer</option>
            {offers.map((o) => (
              <option key={o.id} value={o.id}>
                {o.supplier_name} · {o.raw_title}
              </option>
            ))}
          </select>
          <button
            className="sp-button mt-2"
            disabled={busy || !confirmed || !offerId}
            onClick={() => run("screenshot")}
          >
            Capture Screenshot · 5 credits
          </button>
        </div>
      </div>

      <label htmlFor="utility-credit-consent" className="mt-4 flex items-center gap-2 text-sm">
        <input
          id="utility-credit-consent"
          type="checkbox"
          checked={confirmed}
          disabled={busy}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        I approve spending credits (5–15 per action) on the next utility request.
      </label>

      <p role="status" className="mt-3 text-sm text-slate-700">
        {busy ? "Contacting Scrapingdog…" : message}
      </p>

      {results && results.length > 0 && (
        <div className="sp-table-wrap mt-4">
          <table className="sp-table">
            <thead>
              <tr>
                <th>Distributor</th>
                <th>Address</th>
                <th>Phone</th>
                <th>Rating</th>
                <th>Verify Place &amp; Reviews</th>
              </tr>
            </thead>
            <tbody>
              {results.map((s, i) => (
                <tr key={s.place_id ?? s.data_id ?? i}>
                  <td className="font-semibold text-slate-900">{s.title ?? "Unknown"}</td>
                  <td>{s.address ?? "Unknown"}</td>
                  <td>{s.phone ?? "Unknown"}</td>
                  <td>
                    {s.rating ?? "Unknown"}
                    {s.reviews_count != null ? ` (${s.reviews_count})` : ""}
                  </td>
                  <td>
                    {s.data_id || s.place_id ? (
                      <button
                        type="button"
                        className="sp-button text-xs"
                        disabled={busy || !confirmed}
                        onClick={() => inspectSupplier(s)}
                      >
                        <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                        Places + Reviews ({s.data_id ? "15" : "5"} cr)
                      </button>
                    ) : (
                      <span className="text-xs text-slate-500">No place ID</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedDetails && (
        <div className="mt-4 rounded-xl border border-teal-200 bg-teal-50/50 p-4 text-sm">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="font-bold text-slate-900">
                {String(selectedDetails.place.title ?? "Local distributor profile")}
              </h3>
              <p className="text-xs text-slate-600">
                {String(selectedDetails.place.address ?? "Address unavailable")}
                {selectedDetails.place.phone ? ` · ${String(selectedDetails.place.phone)}` : ""}
                {selectedDetails.place.open_state ? ` · ${String(selectedDetails.place.open_state)}` : ""}
              </p>
            </div>
            {typeof selectedDetails.place.website === "string" && selectedDetails.place.website && (
              <a
                href={selectedDetails.place.website}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-800 underline"
              >
                Website <ExternalLink className="h-3 w-3" aria-hidden="true" />
              </a>
            )}
          </div>
          {selectedDetails.reviews.length > 0 && (
            <ul className="mt-3 space-y-2 border-t border-teal-200/70 pt-3">
              {selectedDetails.reviews.map((rev, idx) => (
                <li key={idx} className="rounded-lg bg-white p-3 text-xs shadow-2xs">
                  <div className="flex items-center justify-between font-semibold text-slate-800">
                    <span>{rev.author}</span>
                    <span className="inline-flex items-center gap-1 text-amber-700">
                      <Star className="h-3 w-3" aria-hidden="true" />
                      {rev.rating ?? "—"} {rev.date ? `· ${rev.date}` : ""}
                    </span>
                  </div>
                  {rev.snippet && <p className="mt-1 text-slate-600">{rev.snippet}</p>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
