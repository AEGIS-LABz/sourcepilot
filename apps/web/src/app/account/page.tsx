"use client";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { createClient } from "@/lib/supabase/client";
import { API_BASE } from "@/lib/api";
import { ProviderUsage } from "@/components/ProviderUsage";

interface Activity { id: string; event_type: string; project_id: string; metadata: Record<string, unknown>; created_at: string }

export default function AccountPage() {
  const [email, setEmail] = useState("");
  const [events, setEvents] = useState<Activity[]>([]);
  const [loading, setLoading] = useState(true);
  const [activityFailed, setActivityFailed] = useState(false);
  const [activityAttempt, setActivityAttempt] = useState(0);
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const { data, error } = await createClient().auth.getUser();
        if (error || !data.user) { window.location.replace("/login?next=/account"); return; }
        if (active) setEmail(data.user.email ?? "");
        const response = await fetch(`${API_BASE}/api/v1/activity`, { cache: "no-store" });
        if (!response.ok) throw new Error("Could not load your activity. Reload to try again.");
        const activity = await response.json();
        if (active) setEvents(activity.events);
      } catch (e) { if (active) { setActivityFailed(true); setError(e instanceof Error ? e.message : "Account unavailable"); } }
      finally { if (active) setLoading(false); }
    }
    load(); return () => { active = false; };
  }, [activityAttempt]);
  async function updatePassword(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try { const { error } = await createClient().auth.updateUser({ password }); if (error) throw error; setPassword(""); setMessage("Password updated."); }
    catch (e) { setError(e instanceof Error ? e.message : "Password update failed"); } finally { setBusy(false); }
  }
  async function signOut() {
    setBusy(true); setError("");
    try {
      const { error } = await createClient().auth.signOut();
      if (error) throw error;
      window.location.replace("/login");
    } catch (error) { setError(error instanceof Error ? error.message : "Sign out failed. Retry when connected."); }
    finally { setBusy(false); }
  }
  return <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6"><div className="sp-page-heading flex flex-wrap items-center justify-between gap-4"><div className="min-w-0"><p className="sp-eyebrow mb-2">Your workspace</p><h1 className="text-2xl font-bold tracking-tight">Account &amp; activity</h1><p className="mt-1 break-all text-sm text-slate-600">{email || "Your private procurement workspace"}</p></div><div className="flex flex-wrap gap-2"><Link className="sp-button" href="/dashboard">Open Dashboard</Link><Link className="sp-button" href="/settings">API Settings</Link><button className="sp-button" onClick={signOut} disabled={busy}>Sign Out</button></div></div>
    {error && <p role="alert" className="mt-4 rounded-xl bg-red-50 p-4 text-sm text-red-700">{error}</p>}
    <ProviderUsage />
    <div className="mt-8 grid items-start gap-6 lg:grid-cols-[300px_minmax(0,1fr)]"><section className="rounded-2xl border border-slate-200 bg-white p-5"><h2 className="font-bold">Account security</h2><p className="mt-2 text-xs text-slate-500">Use this form after opening a recovery link, or to change your current password.</p><form className="mt-4 space-y-3" onSubmit={updatePassword}><label className="text-xs font-semibold" htmlFor="account-password">New password</label><input className="sp-input" id="account-password" type="password" autoComplete="new-password" minLength={12} maxLength={200} value={password} onChange={e => setPassword(e.target.value)} disabled={busy} required /><p className="text-xs text-slate-500">At least 12 characters.</p><button className="sp-button w-full bg-teal-700 text-white" disabled={busy || !email}>Update Password</button>{message && <p role="status" className="text-sm text-teal-800">{message}</p>}</form></section>
      <section className="min-w-0"><h2 className="font-bold">Recent procurement activity</h2><p className="mt-1 text-xs text-slate-500">Latest 100 project edits, research updates, solves, rescue simulations and draft actions, saved in Supabase.</p>{loading ? <div aria-busy="true" className="mt-4 h-64 animate-pulse rounded-xl bg-slate-200" /> : activityFailed ? <div className="mt-4 rounded-xl border border-red-200 p-5"><p className="text-sm">Activity is unavailable. Your records have not been treated as empty.</p><button className="sp-button mt-3" onClick={() => { setActivityFailed(false); setLoading(true); setError(""); setActivityAttempt(previous => previous + 1); }}>Retry activity</button></div> : !events.length ? <p className="mt-4 rounded-xl border border-dashed border-slate-300 p-6 text-sm text-slate-600">No activity yet. Create a procurement request to start your history.</p> : <div role="region" aria-label="Account activity" tabIndex={0} className="sp-table-wrap mt-4"><table className="sp-table"><thead><tr><th>Event</th><th>Project</th><th>Recorded</th></tr></thead><tbody>{events.map(event => <tr key={event.id}><td className="font-semibold">{event.event_type.replaceAll(".", " · ").replaceAll("_", " ")}</td><td><Link className="text-teal-800 underline" href={`/projects/${event.project_id}`}>Open project</Link></td><td className="whitespace-nowrap text-xs">{new Date(event.created_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST</td></tr>)}</tbody></table></div>}</section>
    </div>
  </div>;
}
