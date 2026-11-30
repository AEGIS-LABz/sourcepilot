"use client";
import { useState } from "react";
import Link from "next/link";
import { API_BASE } from "@/lib/api";

export default function JoinProject() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function accept() {
    setBusy(true); setError("");
    try {
      let pending: string | null = null;
      try { pending = sessionStorage.getItem("sourcepilot-pending-invite"); } catch { /* The original invitation link remains usable. */ }
      const token = new URLSearchParams(window.location.hash.slice(1)).get("token") || pending;
      if (!token) throw new Error("This link has no invitation token. Ask the project owner for a new link.");
      const response = await fetch(`${API_BASE}/api/v1/invites/accept`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
      if (response.status === 401) {
        try { sessionStorage.setItem("sourcepilot-pending-invite", token); }
        catch { throw new Error("Sign in first, then open your original invitation link again. This browser cannot retain the invitation during sign-in."); }
        const login = new URL("/login", window.location.origin); login.searchParams.set("next", "/join"); window.location.assign(login.href); return;
      }
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Unable to accept invitation. Ask the owner for a new link.");
      try { sessionStorage.removeItem("sourcepilot-pending-invite"); } catch { /* Access is already recorded by the server. */ }
      window.location.replace(`/projects/${data.project_id}`);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to accept invitation"); setBusy(false); }
  }
  return <div className="mx-auto my-12 max-w-lg px-4"><section className="rounded-2xl border border-slate-200 bg-white p-7"><p className="text-sm font-semibold text-teal-700">SourcePilot · Project invitation</p><h1 className="mt-3 text-2xl font-bold">Join the purchasing review</h1><p className="mt-3 text-sm text-slate-600">Sign in with the confirmed email address invited by the owner. Invitation links expire after 48 hours and can be used once.</p>{error && <p role="alert" className="mt-4 text-sm text-red-700">{error}</p>}<button className="sp-button mt-6 bg-teal-700 text-white" disabled={busy} onClick={accept}>{busy ? "Checking invitation…" : "Accept invitation"}</button><Link href="/dashboard" className="ml-4 text-sm text-teal-700 underline">My projects</Link></section></div>;
}
