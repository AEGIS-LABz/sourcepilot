"use client";
/**
 * Optional UI slots for upcoming Scrapingdog capabilities.
 * - Hidden unless a handler is passed or NEXT_PUBLIC_SP_PREVIEW_FEATURES=1.
 * - With the flag but no handler, they render disabled with a "Backend pending" note.
 * - They never compute prices; results must come from the API.
 */
import Image from "next/image";
import { Camera, LineChart, Radar } from "lucide-react";
import { PREVIEW_FEATURES } from "@/lib/features";

export type ResearchDepth = "standard" | "deep_market_scan";
export type ProofImage = { src: string; alt: string; capturedAt?: string; sourceUrl?: string };

function Pending() {
  return <span className="sp-pill sp-pill--neutral">Backend pending</span>;
}

export function ResearchDepthToggle({ value, onChange, disabled = false }: {
  value: ResearchDepth; onChange?: (next: ResearchDepth) => void; disabled?: boolean;
}) {
  if (!onChange && !PREVIEW_FEATURES) return null;
  const locked = disabled || !onChange;
  return <fieldset className="sp-card p-4 no-print">
    <legend className="sr-only">Live research depth</legend>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Radar className="h-4 w-4 text-teal-700" aria-hidden="true" />Research depth {!onChange && <Pending />}</p>
        <p className="mt-1 text-xs text-slate-600">{value === "deep_market_scan"
          ? "Per-SKU concurrent research, multi-seller offer checks, conditional shopping results and shipping-policy corroboration. Uses more credits."
          : "Search and product pages per requirement within your per-run credit cap."}</p>
      </div>
      <div className="sp-segment" role="group" aria-label="Research depth">
        {(["standard", "deep_market_scan"] as const).map(option => <button key={option} type="button" aria-pressed={value === option} disabled={locked} onClick={() => onChange?.(option)}>
          {option === "standard" ? "Standard" : "Deep market scan"}
        </button>)}
      </div>
    </div>
  </fieldset>;
}

export function ProofPackButton({ lineCount, onCapture, busy = false, disabled = false }: {
  lineCount: number; onCapture?: () => void; busy?: boolean; disabled?: boolean;
}) {
  if (!onCapture && !PREVIEW_FEATURES) return null;
  return <div className="flex flex-wrap items-center gap-2 no-print">
    <button type="button" className="sp-button" disabled={disabled || busy || !onCapture || lineCount === 0} onClick={onCapture}>
      <Camera className="h-4 w-4" aria-hidden="true" />{busy ? "Capturing proofs…" : `Capture visual proof pack · ${lineCount} line${lineCount === 1 ? "" : "s"}`}
    </button>
    {!onCapture && <Pending />}
  </div>;
}

export function MarketBenchmarkButton({ lineCount, onBenchmark, busy = false, disabled = false }: {
  lineCount: number; onBenchmark?: () => void; busy?: boolean; disabled?: boolean;
}) {
  if (!onBenchmark && !PREVIEW_FEATURES) return null;
  return <div className="flex flex-wrap items-center gap-2 no-print">
    <button type="button" className="sp-button" disabled={disabled || busy || !onBenchmark || lineCount === 0} onClick={onBenchmark}>
      <LineChart className="h-4 w-4" aria-hidden="true" />{busy ? "Benchmarking…" : "Benchmark quote against live market"}
    </button>
    {!onBenchmark && <Pending />}
  </div>;
}

export function ProofThumbnails({ proofs, title = "Visual proof" }: { proofs?: ProofImage[]; title?: string }) {
  if (!proofs?.length) return null;
  return <section aria-label={title} className="space-y-2">
    <h2 className="text-xs font-bold uppercase tracking-wider text-slate-500">{title} ({proofs.length})</h2>
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      {proofs.map((proof, index) => <li key={proof.src + index} className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
        <a href={proof.sourceUrl ?? proof.src} target="_blank" rel="noopener noreferrer" className="block">
          <Image src={proof.src} alt={proof.alt} width={320} height={200} unoptimized className="h-28 w-full object-cover object-top" />
        </a>
        {proof.capturedAt && <p className="px-2 py-1.5 text-[11px] text-slate-500">Captured {new Date(proof.capturedAt).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST</p>}
      </li>)}
    </ul>
  </section>;
}
