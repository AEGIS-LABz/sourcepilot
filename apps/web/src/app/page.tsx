import Link from "next/link";
import { ArrowDown, ArrowRight, ArrowUpRight, Check, CheckCircle2, ClipboardList, FileSearch, Fingerprint, Layers3, PackageCheck, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { BenchmarkComparison } from "@/components/workspace/BenchmarkComparison";
import { WorkflowTabs } from "@/components/WorkflowTabs";
import { BrandLogo } from "@/components/BrandLogo";

const capabilities = [
  { icon: Fingerprint, number: "01", title: "The right part. Every time.", body: "Pin counts, voltage, variants and pack sizes are checked before an offer reaches your plan.", detail: "Specification checks", tone: "bg-teal-50 text-teal-800" },
  { icon: Layers3, number: "02", title: "See the whole order.", body: "Compare complete costs across suppliers, including pack multiples, order minimums and known shipping.", detail: "Complete-order optimisation", tone: "bg-amber-50 text-amber-800" },
  { icon: FileSearch, number: "03", title: "Make the numbers add up.", body: "Check quotation arithmetic, spot missing specifications and prepare a supplier follow-up.", detail: "Quotation review", tone: "bg-slate-100 text-slate-700" },
  { icon: ShieldCheck, number: "04", title: "A decision you can explain.", body: "Follow the source evidence, compare revisions and take a reviewed plan through approval and handoff.", detail: "Evidence & approvals", tone: "bg-slate-100 text-slate-700" },
];

function PurchasingPreview() {
  return <div className="landing-preview">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/15 px-5 py-4 sm:px-7">
      <span className="inline-flex items-center gap-2 text-sm font-semibold text-white"><PackageCheck size={18} aria-hidden="true" />Your purchasing workspace</span>
      <span className="rounded-full border border-white/20 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-teal-100">Illustrative preview</span>
    </div>
    <div className="px-5 py-6 sm:px-7 sm:py-7">
      <div className="mb-6 flex items-center gap-2 text-xs text-teal-100">
        <span className="inline-flex items-center gap-1.5"><Check size={13} aria-hidden="true" />Requirements</span><span className="h-px flex-1 bg-white/20" aria-hidden="true" />
        <span className="rounded-full bg-white px-3 py-1.5 font-bold text-teal-950">Compare</span><span className="h-px flex-1 bg-white/20" aria-hidden="true" /><span>Approve</span>
      </div>
      <p className="text-xs font-medium tracking-wider text-teal-100">LAB EQUIPMENT / PILOT BATCH</p>
      <h2 className="mt-2 text-2xl font-semibold tracking-tight text-white">From list to shortlist.</h2>
      <p className="mt-2 text-sm leading-relaxed text-teal-100">The details that matter, checked in one place.</p>
      <div className="mt-6 overflow-hidden rounded-xl bg-white text-slate-900 shadow-lg">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-slate-500"><span>Requirement</span><span>Specification gate</span></div>
        {[{ name: "ESP32 development board", spec: "38-pin · Wi-Fi + Bluetooth", status: "Pin count checked" }, { name: "DHT22 sensor", spec: "Temperature & humidity", status: "Variant checked" }, { name: "HC-SR04 module", spec: "Ultrasonic distance sensor", status: "Model checked" }].map(item =>
          <div key={item.name} className="preview-row flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-4 last:border-0">
            <div className="min-w-0"><p className="text-[13px] font-semibold">{item.name}</p><p className="mt-1 text-[11px] text-slate-500">{item.spec}</p></div>
            <span className="inline-flex shrink-0 items-center gap-1.5 text-[11px] font-semibold text-teal-800"><CheckCircle2 size={14} aria-hidden="true" /><span>{item.status}</span></span>
          </div>)}
      </div>
      <div className="mt-5 flex items-start gap-3 rounded-xl border border-amber-200/30 bg-amber-100/10 p-3.5">
        <ShieldCheck className="mt-0.5 shrink-0 text-amber-200" size={17} aria-hidden="true" />
        <p className="text-xs leading-relaxed text-teal-50"><strong className="font-semibold text-white">You stay in control.</strong> Unknown charges stay visible. Every purchasing draft needs your approval.</p>
      </div>
      <Link href="/sample" className="mt-5 inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-white underline-offset-4 hover:underline">Explore the working sample <ArrowUpRight size={16} aria-hidden="true" /></Link>
    </div>
  </div>;
}

export default function LandingPage() {
  return <div className="landing-page">
    <section className="landing-hero relative overflow-hidden border-b border-slate-200/80">
      <div className="relative mx-auto grid max-w-7xl items-center gap-12 px-4 py-12 sm:px-6 sm:py-16 lg:grid-cols-[1.05fr_1fr] lg:gap-16 lg:py-20">
        <div className="min-w-0">
          <p className="inline-flex items-center gap-2 text-xs font-semibold tracking-wide text-teal-900"><span className="h-1.5 w-1.5 rounded-full bg-teal-700" aria-hidden="true" />A clearer way to buy for your next build</p>
          <h1 className="mt-6 max-w-2xl text-[2.65rem] font-semibold leading-[1.06] tracking-[-0.055em] text-slate-950 sm:text-6xl lg:text-[4.35rem]">Great builds start with <span className="landing-headline-accent">smarter buying.</span></h1>
          <p className="mt-6 max-w-lg text-base leading-relaxed text-slate-600 sm:text-lg">Turn a parts list or supplier quotation into a purchasing plan you can verify. Compare the whole order, check the evidence, and buy with confidence.</p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Link href="/projects/new" className="sp-button sp-button--accent min-h-12 px-6 text-sm">Source a parts list <ArrowRight size={17} aria-hidden="true" /></Link>
            <Link href="/projects/new?mode=quotation" className="sp-button min-h-12 bg-white/80 px-5 text-sm"><FileSearch size={17} aria-hidden="true" />Check a quotation</Link>
          </div>
          <p className="mt-4 text-sm text-slate-500">Just exploring? <Link href="/sample" className="inline-flex min-h-9 items-center gap-1 font-semibold text-teal-800 underline decoration-teal-800/30 underline-offset-4 hover:decoration-teal-800">Try the sample <ArrowUpRight size={14} aria-hidden="true" /></Link> · No account needed</p>
          <div className="mt-8 flex flex-wrap gap-x-5 gap-y-2 border-t border-slate-200 pt-5 text-xs font-medium text-slate-600">
            {["Vendor-neutral", "Sources attached", "Human-approved"].map(item => <span key={item} className="inline-flex items-center gap-1.5"><Check size={14} className="text-teal-700" aria-hidden="true" />{item}</span>)}
          </div>
        </div>
        <PurchasingPreview />
      </div>
    </section>
    <div className="border-b border-slate-200 bg-white">
      <div className="mx-auto grid max-w-7xl gap-4 px-4 py-5 text-sm text-slate-600 sm:grid-cols-3 sm:px-6 sm:py-6">
        {[{ icon: ClipboardList, title: "Start with what you have", body: "Parts list, BOM or supplier quote" }, { icon: SlidersHorizontal, title: "Compare what matters", body: "Cost, suppliers and verification" }, { icon: PackageCheck, title: "Move forward with clarity", body: "Reviewed plans and purchasing drafts" }].map(item => <div key={item.title} className="flex items-center gap-3"><item.icon size={21} className="shrink-0 text-teal-700" aria-hidden="true" /><div><p className="text-xs font-semibold text-slate-900 sm:text-sm">{item.title}</p><p className="mt-0.5 text-xs text-slate-500">{item.body}</p></div></div>)}
      </div>
    </div>
    <section aria-labelledby="capabilities-title" className="mx-auto max-w-7xl px-4 py-14 sm:px-6 lg:py-20">
      <div className="flex flex-wrap items-end justify-between gap-5"><div><p className="sp-eyebrow">Made for the details</p><h2 id="capabilities-title" className="mt-3 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">Less guesswork. Better decisions.</h2></div><p className="max-w-sm text-sm leading-relaxed text-slate-600">For electronics and laboratory procurement, where the cheapest listing is only part of the picture.</p></div>
      <div className="mt-9 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {capabilities.map(item => <article key={item.number} className="landing-capability rounded-2xl border border-slate-200 bg-white p-6"><div className="flex items-center justify-between"><span className={`grid h-11 w-11 place-items-center rounded-xl ${item.tone}`}><item.icon size={22} aria-hidden="true" /></span><span className="font-mono text-xs text-slate-400">{item.number}</span></div><p className="mt-7 text-[10px] font-bold uppercase tracking-wider text-slate-500">{item.detail}</p><h3 className="mt-2 text-lg font-semibold tracking-tight text-slate-900">{item.title}</h3><p className="mt-3 text-sm leading-relaxed text-slate-600">{item.body}</p></article>)}
      </div>
    </section>
    <section id="how-it-works" aria-labelledby="workflow-title" className="border-y border-slate-200 bg-white">
      <div className="mx-auto max-w-7xl px-4 py-14 sm:px-6 lg:py-16"><div className="flex flex-wrap items-end justify-between gap-5"><div><p className="sp-eyebrow">From requirement to ready</p><h2 id="workflow-title" className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">One connected buying workflow.</h2></div><span className="inline-flex items-center gap-2 text-xs font-medium text-slate-500">Explore each stage <ArrowDown size={14} aria-hidden="true" /></span></div><WorkflowTabs /></div>
    </section>
    <section aria-labelledby="comparison-title" className="mx-auto grid max-w-7xl items-center gap-9 px-4 py-14 sm:px-6 lg:grid-cols-[0.8fr_1.2fr] lg:gap-16 lg:py-20">
      <div><p className="sp-eyebrow">Look beyond the unit price</p><h2 id="comparison-title" className="mt-3 text-3xl font-semibold leading-tight tracking-tight text-slate-950 sm:text-4xl">Small details.<br />A different total.</h2><p className="mt-5 text-base leading-relaxed text-slate-600">Pack sizes, minimum orders and shipping can change which supplier is the better buy. See how those details come together in a complete-order comparison.</p><p className="mt-4 text-xs leading-relaxed text-slate-500">This interactive example uses labelled offline data. Real supplier prices, stock and charges need fresh research.</p><Link href="/sample" className="mt-5 inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-teal-800 hover:underline">Compare the sample plans <ArrowRight size={16} aria-hidden="true" /></Link></div>
      <div className="min-w-0"><BenchmarkComparison /></div>
    </section>
    <section aria-labelledby="get-started-title" className="mx-auto max-w-7xl px-4 pb-16 sm:px-6"><div className="landing-cta flex flex-col justify-between gap-8 rounded-3xl px-6 py-10 text-white sm:px-10 lg:flex-row lg:items-center"><div><p className="text-xs font-semibold uppercase tracking-wider text-teal-200">Your next project starts here</p><h2 id="get-started-title" className="mt-3 text-3xl font-semibold tracking-tight">Bring your list. Find your plan.</h2><p className="mt-3 max-w-lg text-sm leading-relaxed text-teal-100">Keep requirements, supplier evidence and approvals together, from the first comparison to purchasing handoff.</p></div><Link href="/projects/new" className="sp-button sp-button--accent min-h-12 shrink-0 px-6 text-sm">Create a sourcing request <ArrowRight size={17} aria-hidden="true" /></Link></div></section>
    <footer className="border-t border-slate-200 bg-white"><div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-7 sm:px-6"><div><BrandLogo size={28} /><p className="mt-1 text-xs text-slate-500">Thoughtful sourcing. Confident decisions.</p></div><nav aria-label="Footer" className="flex flex-wrap gap-x-6 text-xs font-semibold text-slate-600"><Link className="inline-flex min-h-11 items-center hover:text-teal-800" href="/sample">Explore sample</Link><Link className="inline-flex min-h-11 items-center hover:text-teal-800" href="/login">Sign in</Link><a className="inline-flex min-h-11 items-center hover:text-teal-800" href="#how-it-works">How it works</a></nav></div></footer>
  </div>;
}
