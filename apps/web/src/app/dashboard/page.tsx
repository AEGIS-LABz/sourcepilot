"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { SortHeader, compareValues, useSort } from "@/components/SortHeader";
import { Archive, ArchiveRestore, FlaskConical, Pencil, FolderOpen, Inbox, Plus, RefreshCw, Search, TrendingDown, TrendingUp, Wallet } from "lucide-react";
import { API_BASE, formatINR, listProjects, loadDemoBenchmark } from "@/lib/api";
import type { ProjectSummary } from "@/types/procurement";

type WorkProject = ProjectSummary & { archived?: boolean; updated_at?: string };
const stageName = (status: string) => ({ draft: "Review requirements", confirmed: "Find offers", optimised: "Review purchasing plan", research_running: "Research running" }[status] ?? status.replaceAll("_", " "));

const relative = new Intl.RelativeTimeFormat("en-IN", { numeric: "auto" });
function relativeTime(iso: string, now: number | null) {
  const then = new Date(iso).getTime();
  if (!now || Number.isNaN(then)) return new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" });
  const minutes = Math.round((then - now) / 60000);
  if (Math.abs(minutes) < 60) return relative.format(minutes, "minute");
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return relative.format(hours, "hour");
  const days = Math.round(hours / 24);
  if (Math.abs(days) < 14) return relative.format(days, "day");
  return new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric" });
}

export default function DashboardPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<WorkProject[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [hasData, setHasData] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("active");
  const sort = useSort<"updated" | "title" | "cost" | "items">("updated", "desc");
  const [now, setNow] = useState<number | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [editing, setEditing] = useState("");
  const [title, setTitle] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let active = true;
    listProjects().then(res => { if (active) { setProjects(res.projects); setHasData(true); setNow(Date.now()); } }).catch(e => { if (active) setError(e.message); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [attempt]);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (event.key !== "/" || event.metaKey || event.ctrlKey || (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      event.preventDefault(); searchRef.current?.focus();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const filtered = useMemo(() => projects
    .filter(p => (status === "archived" ? p.archived : !p.archived && (status === "active" || p.status === status)) && p.title.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => compareValues(
      sort.key === "title" ? a.title : sort.key === "cost" ? a.best_cost_paise : sort.key === "items" ? a.item_count : a.updated_at,
      sort.key === "title" ? b.title : sort.key === "cost" ? b.best_cost_paise : sort.key === "items" ? b.item_count : b.updated_at,
      sort.dir)), [projects, query, status, sort.key, sort.dir]);
  const activeProjects = projects.filter(p => !p.archived);
  const comparable = activeProjects.filter(p => p.naive_baseline_paise != null && p.best_cost_paise != null);
  const delta = comparable.reduce((n,p) => n + p.naive_baseline_paise! - p.best_cost_paise!, 0);
  const totals = activeProjects.filter(p => p.best_cost_paise != null);
  const compared = projects.filter(p => compareIds.includes(p.id));
  async function update(project: WorkProject, patch: { title?: string; archived?: boolean }) {
    setBusy(project.id); setError("");
    try { const res = await fetch(`${API_BASE}/api/v1/projects/${project.id}`, { method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(patch) }); if(!res.ok) throw new Error("Could not save project changes. Retry without losing your work."); setProjects(rows => rows.map(row => row.id === project.id ? {...row,...patch} : row)); setEditing(""); setNotice(patch.archived === true ? "Project archived. Choose Archived to restore it." : "Project updated."); }
    catch(e) { setError(e instanceof Error ? e.message : "Save failed"); } finally { setBusy(""); }
  }
  async function demo() { setBusy("demo"); setError(""); try { const res=await loadDemoBenchmark(); router.push(`/projects/${res.project_id}`); } catch(e) { setError(e instanceof Error?e.message:"Sample unavailable"); setBusy(""); } }
  const stagePill = (p: WorkProject) => p.archived ? "sp-pill--neutral" : p.status === "optimised" ? "sp-pill--brand" : p.status === "research_running" ? "sp-pill--warn" : "sp-pill--neutral";
  return <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
    <div className="sp-page-heading flex flex-wrap items-end justify-between gap-4">
      <div><p className="sp-eyebrow">Your purchasing work</p><h1 className="mt-1 text-2xl font-bold tracking-tight sm:text-3xl">Procurement dashboard</h1><p className="mt-1.5 text-sm text-slate-600">Continue a request, review a plan or check a supplier quotation.</p></div>
      <div className="flex w-full flex-wrap gap-2 sm:w-auto"><button className="sp-button flex-1 sm:flex-none" disabled={!!busy} onClick={demo}><FlaskConical className="h-4 w-4" aria-hidden="true" />{busy === "demo" ? "Loading…" : "Create demo project"}</button><Link href="/projects/new" className="sp-button sp-button--primary flex-1 sm:flex-none"><Plus className="h-4 w-4" aria-hidden="true" />New request</Link></div>
    </div>
    {error && <div role="alert" className="sp-callout sp-callout--danger mt-5"><p className="font-semibold">{error}</p>{hasData && <p className="mt-0.5">Showing your last loaded data.</p>}<button className="sp-button mt-3" onClick={() => { setError(""); setLoading(true); setAttempt(a=>a+1); }}><RefreshCw className="h-4 w-4" aria-hidden="true" />Retry loading</button></div>}
    <p role="status" className="mt-3 text-sm text-teal-800 empty:hidden">{notice}</p>
    {loading && !hasData ? <div className="mt-5 grid gap-3 sm:grid-cols-3" aria-hidden="true">{[0,1,2].map(i => <div key={i} className="sp-card p-5"><div className="sp-skeleton h-3 w-24" /><div className="sp-skeleton mt-3 h-7 w-36" /></div>)}</div>
    : hasData && <div className="mt-5 grid gap-3 sm:grid-cols-3">
      <div className="sp-card sp-lift p-4"><p className="sp-kpi-label flex items-center gap-1.5"><FolderOpen className="h-3.5 w-3.5" aria-hidden="true" />Active requests</p><p className="sp-kpi-value mt-2">{activeProjects.length}</p><p className="mt-1 text-xs text-slate-500">{projects.length - activeProjects.length} archived</p></div>
      <div className="sp-card sp-lift p-4"><p className="sp-kpi-label flex items-center gap-1.5"><Wallet className="h-3.5 w-3.5" aria-hidden="true" />Known plan totals</p><p className="sp-kpi-value mt-2">{totals.length ? formatINR(totals.reduce((n,p)=>n+p.best_cost_paise!,0)) : <span className="text-base font-semibold text-slate-500">Not yet available</span>}</p><p className="mt-1 text-xs text-slate-500">{totals.length} solved request{totals.length === 1 ? "" : "s"}</p></div>
      <div className={`sp-lift rounded-[var(--radius-card)] border p-4 shadow-[var(--shadow-card)] ${!comparable.length ? "border-slate-200 bg-white" : delta < 0 ? "border-amber-200 bg-amber-50/60" : "border-teal-200 bg-teal-50/60"}`}><p className="sp-kpi-label flex items-center gap-1.5">{delta < 0 ? <TrendingUp className="h-3.5 w-3.5" aria-hidden="true" /> : <TrendingDown className="h-3.5 w-3.5" aria-hidden="true" />}{delta < 0 ? "Net extra cost vs baseline" : "Net savings vs baseline"}</p><p className={`sp-kpi-value mt-2 ${delta < 0 ? "text-amber-800" : "text-teal-800"}`}>{comparable.length ? formatINR(Math.abs(delta)) : <span className="text-base font-semibold text-slate-500">No comparable plans</span>}</p><p className="mt-1 text-xs text-slate-500">{comparable.length} comparable requests · signed net difference</p></div>
    </div>}
    <div className="sp-card mt-5 flex flex-col gap-3 p-3 lg:flex-row lg:items-center">
      <div className="relative min-w-0 flex-1"><label htmlFor="project-search" className="sr-only">Search requests</label><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden="true" /><input ref={searchRef} id="project-search" className="sp-input mt-0 min-h-10 pl-9 pr-10 text-sm" type="search" placeholder="Search requests…" value={query} onChange={e=>setQuery(e.target.value)} /><kbd className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 sm:inline-grid" aria-hidden="true">/</kbd></div>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by stage">
        {[["active", "All active", projects.filter(p => !p.archived).length] as const, ...Array.from(new Set(projects.filter(p => !p.archived).map(p=>p.status))).map(st => [st, stageName(st), projects.filter(p => !p.archived && p.status === st).length] as const), ["archived", "Archived", projects.filter(p => p.archived).length] as const].map(([key, label, count]) =>
          <button key={key} type="button" className="sp-chip" aria-pressed={status === key} onClick={() => setStatus(key)}>{label}<span className="sp-chip__count">{count}</span></button>)}
      </div>
      <div className="flex items-center gap-2 lg:w-52"><label htmlFor="project-sort" className="shrink-0 text-xs font-semibold text-slate-600">Sort</label><select id="project-sort" className="sp-input mt-0 min-h-10 text-sm" value={sort.key} onChange={e => { const k = e.target.value as typeof sort.key; sort.set(k, k === "title" ? "asc" : k === "cost" ? "asc" : "desc"); }}><option value="updated">Recently updated</option><option value="title">Name</option><option value="cost">Known cost</option><option value="items">Items</option></select></div>
    </div>
    {compared.length > 0 && <section aria-labelledby="compare-title" className="mt-5 rounded-[var(--radius-card)] border border-teal-200 bg-teal-50/70 p-5"><div className="flex flex-wrap items-center justify-between gap-2"><h2 id="compare-title" className="font-bold text-teal-950">Comparing {compared.length} request{compared.length === 1 ? "" : "s"}</h2><button className="sp-button sp-button--sm" onClick={()=>setCompareIds([])}>Clear</button></div><div className="mt-3 grid gap-3 sm:grid-cols-3">{compared.map(p=><div key={p.id} className="rounded-lg border border-teal-100 bg-white p-3"><Link className="font-semibold text-teal-900 underline-offset-2 hover:underline" href={`/projects/${p.id}`}>{p.title}</Link><p className="mt-2 text-lg font-bold tabular-nums">{formatINR(p.best_cost_paise)}</p><p className="text-xs text-slate-600">Budget {p.budget_paise == null ? "no cap" : <span className="tabular-nums">{formatINR(p.budget_paise)}</span>} · {p.supplier_count ?? "Unknown"} suppliers</p></div>)}</div></section>}
    {loading && !hasData ? <div className="sp-card mt-5 space-y-3 p-5" role="status" aria-label="Loading your requests">{[0,1,2,3].map(i => <div key={i} className="sp-skeleton h-10 w-full" />)}</div>
    : hasData && projects.length === 0 ? <div className="mt-5 rounded-[var(--radius-card)] border border-dashed border-slate-300 bg-white p-10 text-center"><Inbox className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" /><h2 className="mt-3 font-bold">No requests yet</h2><p className="mx-auto mt-1 max-w-sm text-sm text-slate-600">Start from a parts list or a supplier quotation, or load the labelled offline demo.</p><div className="mt-4 flex flex-wrap justify-center gap-2"><Link href="/projects/new" className="sp-button sp-button--primary">New request</Link><button className="sp-button" disabled={!!busy} onClick={demo}>Create demo project</button></div></div>
    : hasData && filtered.length === 0 ? <div className="mt-5 rounded-[var(--radius-card)] border border-dashed border-slate-300 bg-white p-8 text-center"><h2 className="font-bold">No requests in this view</h2><p className="mt-1 text-sm text-slate-600">Change your filters or start a new request.</p></div>
    : hasData && <div className="sp-table-wrap mt-5" role="region" aria-label="Procurement requests" tabIndex={0}><table className="sp-table sp-table--dense"><thead><tr><th><span className="sr-only">Compare</span><span aria-hidden="true">Cmp</span></th><SortHeader label="Request" sortKey="title" state={sort} /><th>Next step</th><SortHeader label="Items" sortKey="items" state={sort} align="right" defaultDir="desc" /><SortHeader label="Known plan" sortKey="cost" state={sort} align="right" /><SortHeader label="Updated" sortKey="updated" state={sort} defaultDir="desc" /><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{filtered.map(p=><tr key={p.id} className={compareIds.includes(p.id) ? "bg-teal-50/60" : ""}><td><label className="sr-only" htmlFor={`compare-${p.id}`}>Compare {p.title}</label><input id={`compare-${p.id}`} className="h-4 w-4 accent-teal-700" type="checkbox" checked={compareIds.includes(p.id)} disabled={!compareIds.includes(p.id)&&compareIds.length>=3} onChange={e=>setCompareIds(ids=>e.target.checked?[...ids,p.id]:ids.filter(id=>id!==p.id))}/></td><td className="min-w-48"><Link className="font-semibold text-slate-900 underline-offset-2 hover:text-teal-800 hover:underline" href={`/projects/${p.id}`}>{p.title}</Link><p className="mt-1">{p.source_type === "demo_snapshot" ? <span className="sp-pill sp-pill--warn">Offline demo</span> : <span className="text-xs text-slate-500">Buyer request</span>}</p>{editing===p.id&&<form className="mt-3" onSubmit={e=>{e.preventDefault();update(p,{title:title.trim()});}}><label htmlFor={`title-${p.id}`} className="sr-only">Request name</label><input id={`title-${p.id}`} className="sp-input" value={title} onChange={e=>setTitle(e.target.value)} required maxLength={200} disabled={!!busy}/><div className="mt-2 flex gap-2"><button className="sp-button sp-button--sm sp-button--primary" disabled={!!busy||!title.trim()}>Save</button><button className="sp-button sp-button--sm" type="button" onClick={()=>setEditing("")}>Cancel</button></div></form>}</td><td><span className={`sp-pill ${stagePill(p)}`}><span className="sp-dot" aria-hidden="true" />{p.archived ? "Archived" : stageName(p.status)}</span></td><td className="num">{p.item_count}</td><td className="num font-semibold">{p.best_cost_paise == null ? <span className="font-normal text-slate-500">Not solved</span> : formatINR(p.best_cost_paise)}</td><td className="whitespace-nowrap text-xs text-slate-600">{p.updated_at ? <time dateTime={p.updated_at} title={new Date(p.updated_at).toLocaleString("en-IN",{timeZone:"Asia/Kolkata"})+" IST"}>{relativeTime(p.updated_at, now)}</time> : "Unavailable"}</td><td><div className="flex items-center justify-end gap-1"><Link className="sp-button sp-button--sm sp-button--primary" href={`/projects/${p.id}`}>Continue</Link><button className="sp-button sp-button--sm sp-button--ghost" disabled={!!busy} onClick={()=>{setEditing(p.id);setTitle(p.title);}} aria-label={`Rename ${p.title}`}><Pencil className="h-3.5 w-3.5" aria-hidden="true" /><span className="hidden xl:inline">Rename</span></button><button className="sp-button sp-button--sm sp-button--ghost" disabled={!!busy} onClick={()=>update(p,{archived:!p.archived})} aria-label={`${p.archived?"Restore":"Archive"} ${p.title}`}>{p.archived ? <ArchiveRestore className="h-3.5 w-3.5" aria-hidden="true" /> : <Archive className="h-3.5 w-3.5" aria-hidden="true" />}<span className="hidden xl:inline">{p.archived?"Restore":"Archive"}</span></button></div></td></tr>)}</tbody></table></div>}
  </div>;
}
