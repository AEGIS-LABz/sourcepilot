"use client";

import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Clock, Cpu, Database, ShieldAlert } from "lucide-react";
import type { ScrapingdogTelemetrySummary } from "@/types/procurement";

function formatDurationSec(totalSeconds: number): string {
  const s = Math.max(0, Math.round(totalSeconds));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return mins > 0 ? `${mins}m ${rem}s` : `${rem}s`;
}

export function TelemetryPanel({
  telemetry,
  liveEvents,
  requirementsCount = 0,
  researchDepth = "standard",
  isRunning = false,
  runStartedAt = null,
}: {
  telemetry: ScrapingdogTelemetrySummary | null;
  liveEvents: Array<{ event: string; data: Record<string, unknown> }>;
  requirementsCount?: number;
  researchDepth?: "standard" | "deep_market_scan";
  isRunning?: boolean;
  runStartedAt?: number | null;
}) {
  const [expandedLog, setExpandedLog] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    if (!isRunning) return;
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [isRunning]);

  const itemCount = Math.max(1, requirementsCount || 1);
  // Bounded estimate based on concurrency semaphore (2-4 parallel items) & calls per item
  const estPerBatchLow = researchDepth === "deep_market_scan" ? 12 : 6;
  const estPerBatchHigh = researchDepth === "deep_market_scan" ? 22 : 12;
  const batches = Math.max(1, Math.ceil(itemCount / 3));
  const estMinSec = batches * estPerBatchLow;
  const estMaxSec = batches * estPerBatchHigh;

  const latestProgress = [...liveEvents].reverse().find((ev) => ev.event === "item_progress")?.data;
  const latestCredit = [...liveEvents].reverse().find((ev) => ev.event === "credit_update")?.data;
  const completedItems = typeof latestProgress?.completed === "number" ? latestProgress.completed : 0;
  const totalItems = typeof latestProgress?.total === "number" && latestProgress.total > 0 ? latestProgress.total : itemCount;
  const activeItemName = typeof latestProgress?.item_name === "string" ? latestProgress.item_name : null;

  const searchesRun = liveEvents.filter((e) => e.event === "search_started").length;
  const offersFoundLive = liveEvents.filter((e) => e.event === "offer_extracted").length;
  const rejectedLive = liveEvents.filter((e) => e.event === "offer_rejected").length;
  const liveCredits =
    typeof latestProgress?.credits_consumed === "number"
      ? latestProgress.credits_consumed
      : typeof latestCredit?.credits_consumed === "number"
      ? latestCredit.credits_consumed
      : null;

  const elapsedSec = runStartedAt ? Math.max(0, Math.floor((nowMs - runStartedAt) / 1000)) : 0;
  const avgSecPerItem = completedItems > 0 && elapsedSec > 0 ? elapsedSec / completedItems : estMaxSec / Math.max(1, totalItems);
  const etaSec = isRunning
    ? Math.max(2, completedItems >= totalItems ? 3 : Math.round(avgSecPerItem * (totalItems - completedItems)))
    : null;
  const progressPct = isRunning
    ? Math.min(96, Math.max(8, Math.round((completedItems / Math.max(1, totalItems)) * 90 + (searchesRun > 0 ? 6 : 2))))
    : telemetry
    ? 100
    : 0;

  return (
    <section
      aria-labelledby="data-intel-heading"
      className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="data-intel-heading" className="text-lg font-bold text-slate-900">
            Scrapingdog Data Intelligence &amp; Telemetry
          </h2>
          <p className="text-xs text-slate-600">
            {telemetry?.credit_accounting_note ||
              "Real-time API observability, cache reuse, and bounded discovery metrics."}
          </p>
        </div>
        {telemetry?.account_status_note && (
          <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
            {telemetry.account_status_note}
          </span>
        )}
      </div>

      {/* Research ETA & Live Progress Banner */}
      <div className={`mt-4 rounded-xl border p-4 ${isRunning ? "border-teal-300 bg-teal-50/70" : "border-slate-200 bg-slate-50"}`}>
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900">
            <Clock className={`h-4 w-4 ${isRunning ? "animate-pulse text-teal-700" : "text-slate-500"}`} aria-hidden="true" />
            {isRunning
              ? `Live scan in progress (${completedItems}/${totalItems} items finished${activeItemName ? ` · latest: ${activeItemName}` : ""})`
              : telemetry
              ? `Last run completed in ${(telemetry.research_duration_ms / 1000).toFixed(1)}s`
              : `Estimated duration for ${requirementsCount || 1} item${requirementsCount === 1 ? "" : "s"} (${researchDepth === "deep_market_scan" ? "Deep scan" : "Standard"}): ~${formatDurationSec(estMinSec)}–${formatDurationSec(estMaxSec)}`}
          </span>
          <span className="font-mono font-semibold tabular-nums text-teal-900">
            {isRunning ? `Elapsed ${formatDurationSec(elapsedSec)} · ETA ~${formatDurationSec(etaSec ?? 0)}` : telemetry ? `${telemetry.requests_made} API calls · ${telemetry.credits_consumed} cr` : `${researchDepth === "deep_market_scan" ? "Deep mode · up to 6 stores/item" : "Standard mode · fast bounded scan"}`}
          </span>
        </div>

        {(isRunning || liveEvents.length > 0) && (
          <div className="mt-3 space-y-2">
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuenow={progressPct} aria-valuemin={0} aria-valuemax={100} aria-label="Research completion progress">
              <div
                className={`h-full rounded-full transition-all duration-500 ${isRunning ? "bg-teal-600" : "bg-emerald-600"}`}
                style={{ width: `${progressPct}%` }}
              />
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-600">
              <span>Searches started: <strong className="text-slate-900 tabular-nums">{searchesRun}</strong></span>
              <span>Valid offers extracted: <strong className="text-emerald-800 tabular-nums">{offersFoundLive}</strong></span>
              <span>Spec rejected: <strong className="text-amber-900 tabular-nums">{rejectedLive}</strong></span>
              {liveCredits !== null && <span>Live credits used: <strong className="text-teal-800 tabular-nums">{liveCredits} cr</strong></span>}
            </div>
          </div>
        )}
      </div>

      {telemetry ? (
        <>
          <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-500">Scrapingdog Requests</p>
              <p className="mt-1 text-xl font-bold text-slate-900">
                {telemetry.requests_made}{" "}
                <span className="text-xs font-normal text-slate-600">
                  ({telemetry.successful_requests} ok / {telemetry.failed_requests} failed)
                </span>
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-500">Credits &amp; Cache Hits</p>
              <p className="mt-1 text-xl font-bold text-teal-700">
                {telemetry.credits_consumed} credits{" "}
                <span className="text-xs font-normal text-slate-600">
                  ({telemetry.cache_hits} cache hits)
                </span>
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-500">Offers &amp; Rejections</p>
              <p className="mt-1 text-xl font-bold text-slate-900">
                {telemetry.offers_extracted} offers{" "}
                <span className="text-xs font-normal text-red-600">
                  ({telemetry.incompatible_rejected} rejected)
                </span>
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-500">Evidence &amp; Latency</p>
              <p className="mt-1 text-xl font-bold text-slate-900">
                {telemetry.evidence_coverage_pct}%{" "}
                <span className="text-xs font-normal text-slate-600">
                  ({telemetry.research_duration_ms} ms / solver {telemetry.optimisation_duration_ms} ms)
                </span>
              </p>
            </div>
          </div>

          {Object.keys(telemetry.by_endpoint).length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2">
              {Object.entries(telemetry.by_endpoint).map(([ep, count]) => (
                <span
                  key={ep}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1 font-mono text-xs text-teal-800"
                >
                  <Cpu className="h-3 w-3" aria-hidden="true" />
                  {ep}: {count}
                </span>
              ))}
            </div>
          )}

          {telemetry.logs.length > 0 && (
            <div className="mt-4">
              <button
                type="button"
                onClick={() => setExpandedLog((v) => !v)}
                aria-expanded={expandedLog}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-teal-700 hover:underline"
              >
                {expandedLog ? (
                  <>
                    <ChevronUp className="h-4 w-4" aria-hidden="true" /> Hide Scrapingdog Investigation Log ({telemetry.logs.length})
                  </>
                ) : (
                  <>
                    <ChevronDown className="h-4 w-4" aria-hidden="true" /> Expand Scrapingdog Investigation Log ({telemetry.logs.length})
                  </>
                )}
              </button>
              {expandedLog && (
                <div className="mt-2 max-h-64 overflow-auto rounded-xl border border-slate-200 bg-slate-950 p-3 font-mono text-xs text-slate-200">
                  {telemetry.logs.map((l, i) => (
                    <div key={i} className="border-b border-slate-800 py-1.5 last:border-0">
                      <span className={l.success ? "text-emerald-400" : "text-red-400"}>
                        [{l.endpoint}]
                      </span>{" "}
                      <span className="text-slate-300">{l.target}</span> — HTTP{" "}
                      {l.http_status ?? "ERR"} · {l.credits_charged} cr · {l.latency_ms}ms
                      {l.cache_hit ? " (CACHE HIT)" : ""}
                      {l.error ? ` — ${l.error}` : ""}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      ) : (
        <div className="mt-4 flex items-center gap-2 text-sm text-slate-600">
          <Database className="h-4 w-4 text-slate-400" aria-hidden="true" />
          No live Scrapingdog run executed yet for this project.
        </div>
      )}

      {liveEvents.length > 0 && (
        <div className="mt-5">
          <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
            Live SSE Operational Feed
          </p>
          <div className="max-h-56 overflow-auto rounded-xl border border-slate-200 bg-slate-950 p-3 font-mono text-xs text-slate-100">
            {liveEvents.map((ev, idx) => (
              <div key={idx} className="py-1">
                <span
                  className={
                    ev.event === "offer_rejected"
                      ? "text-amber-400"
                      : ev.event === "api_error"
                      ? "text-red-400"
                      : "text-teal-400"
                  }
                >
                  {ev.event}
                </span>{" "}
                <span className="text-slate-300">{JSON.stringify(ev.data)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {telemetry && telemetry.incompatible_rejected > 0 && (
        <div className="mt-4 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
          <ShieldAlert className="h-4 w-4 shrink-0 text-amber-600" aria-hidden="true" />
          Hard specification gate blocked {telemetry.incompatible_rejected} cheaper/incompatible
          variant(s) from entering strict CP-SAT optimisation.
        </div>
      )}
    </section>
  );
}
