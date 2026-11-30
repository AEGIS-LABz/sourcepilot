"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE } from "@/lib/api";

type Role = "owner" | "buyer" | "reviewer" | "approver";
interface Team { role: Role; viewer_id?: string; members: { user_id: string; role: Role }[]; invites: { id: string; recipient_email: string; role: Role; expires_at: string; accepted_at: string | null; revoked_at: string | null }[]; comments: { id: string; author_id: string; body: string; created_at: string }[] }

async function request<T>(path: string, method = "GET", body?: object): Promise<T> {
  const response = await fetch(`${API_BASE}/api/v1/${path}`, { method, cache: "no-store", headers: body ? { "Content-Type": "application/json" } : undefined, body: body ? JSON.stringify(body) : undefined });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Unable to update project access. Try again.");
  return data;
}

export function ProjectTeam({ projectId }: { projectId: string }) {
  const [team, setTeam] = useState<Team | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Exclude<Role, "owner">>("reviewer");
  const [comment, setComment] = useState("");
  const [inviteLink, setInviteLink] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [removeUser, setRemoveUser] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const load = useCallback(async () => { const data = await request<Team>(`projects/${projectId}/team`); setTeam(data); return data; }, [projectId]);
  useEffect(() => { let active = true; request<Team>(`projects/${projectId}/team`).then(data => { if (active) { setTeam(data); const key = `sourcepilot-comment:${projectId}:${data.viewer_id ?? "buyer"}`; try { setComment(sessionStorage.getItem(key) ?? ""); } catch { /* Storage can be unavailable. */ } } }).catch(e => { if (active) setError(e.message); }); return () => { active = false; }; }, [projectId]);
  async function perform(action: () => Promise<void>) { setBusy(true); setError(""); setMessage(""); try { await action(); } catch (e) { setError(e instanceof Error ? e.message : "Request failed"); } finally { setBusy(false); } }
  const storageKey = `sourcepilot-comment:${projectId}:${team?.viewer_id ?? "buyer"}`;
  function changeComment(value: string) { setComment(value); try { sessionStorage.setItem(storageKey, value); } catch { /* The textarea still works without storage. */ } }
  async function createInvite() { const data = await request<{ token: string }>(`projects/${projectId}/invites`, "POST", { recipient_email: email, role }); setInviteLink(`${window.location.origin}/join#token=${encodeURIComponent(data.token)}`); setEmail(""); await load(); setMessage("Invitation created. Copy the link and share it with the invited person. No email was sent."); }
  async function postComment() { await request(`projects/${projectId}/comments`, "POST", { body: comment }); changeComment(""); await load(); setMessage("Comment posted."); }
  return <section className="rounded-2xl border border-slate-200 bg-white p-5 no-print">
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-bold">Team review &amp; project access</h2>{team && <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold">Your role: {team.role}</span>}</div>
    <p className="mt-2 text-sm text-slate-600">Buyers edit and research. Reviewers read and comment. Approvers review and sign off. The owner manages access.</p>
    {error && <p role="alert" className="mt-3 text-sm text-red-700">{error} <button className="underline" disabled={busy} onClick={() => perform(async () => { await load(); })}>Retry</button></p>}
    {!team && !error && <p className="mt-3 text-sm" role="status">Loading project access…</p>}
    {team?.role === "owner" && <form className="mt-4 grid gap-3 sm:grid-cols-[1fr_180px_auto]" onSubmit={e => { e.preventDefault(); perform(createInvite); }}><div><label className="text-sm font-semibold" htmlFor={`invite-email-${projectId}`}>Invited email</label><input id={`invite-email-${projectId}`} className="sp-input" type="email" value={email} disabled={busy} required maxLength={320} onChange={e => setEmail(e.target.value)} /></div><div><label className="text-sm font-semibold" htmlFor={`invite-role-${projectId}`}>Access role</label><select id={`invite-role-${projectId}`} className="sp-input" value={role} disabled={busy} onChange={e => setRole(e.target.value as Exclude<Role, "owner">)}><option value="reviewer">Reviewer</option><option value="buyer">Buyer</option><option value="approver">Approver</option></select></div><button className="sp-button self-end" disabled={busy}>Create invitation</button></form>}
    {inviteLink && <div className="mt-3 rounded-xl bg-teal-50 p-3"><label className="text-sm font-semibold" htmlFor={`invite-link-${projectId}`}>Recipient-bound link · expires in 48 hours</label><input id={`invite-link-${projectId}`} className="sp-input" readOnly value={inviteLink} /><button className="sp-button mt-2" onClick={() => perform(async () => { await navigator.clipboard.writeText(inviteLink); setMessage("Invitation link copied."); })}>Copy invitation link</button></div>}
    {team && <><ul className="mt-4 divide-y divide-slate-100">{team.members.map(member => <li className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm" key={member.user_id}><span>Account {member.user_id.slice(0, 8)} · {member.role}</span>{team.role === "owner" && <button className="sp-button" disabled={busy} onClick={() => { setRemoveUser(member.user_id); dialog.current?.showModal(); }}>Remove access</button>}</li>)}</ul>
      {team.role === "owner" && team.invites.filter(i => !i.accepted_at && !i.revoked_at).map(invite => <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-sm" key={invite.id}><span>{invite.recipient_email} · {invite.role} · {new Date(invite.expires_at) > new Date() ? "Pending" : "Expired"}</span><button className="sp-button" disabled={busy} onClick={() => perform(async () => { await request(`projects/${projectId}/invites/${invite.id}`, "DELETE"); setInviteLink(""); await load(); setMessage("Invitation revoked."); })}>Revoke invitation</button></div>)}
      <form className="mt-5 border-t border-slate-200 pt-4" onSubmit={e => { e.preventDefault(); perform(postComment); }}><label className="text-sm font-semibold" htmlFor={`team-comment-${projectId}`}>Review comment</label><textarea id={`team-comment-${projectId}`} className="sp-input min-h-24" value={comment} disabled={busy} required maxLength={5000} onChange={e => changeComment(e.target.value)} /><p className="mt-1 text-xs text-slate-500">Unposted text is retained for this account in the current browser session. Comments are visible to project members.</p><button className="sp-button mt-2" disabled={busy || !comment.trim()}>Post comment</button></form>
      <ol className="mt-4 space-y-3">{team.comments.map(c => <li key={c.id} className="rounded-xl bg-slate-50 p-3"><p className="text-xs text-slate-500">Account {c.author_id.slice(0, 8)} · {new Date(c.created_at).toLocaleString("en-IN")}</p><p className="mt-1 whitespace-pre-wrap text-sm">{c.body}</p></li>)}</ol></>}
    <p role="status" className="mt-3 text-sm text-teal-800">{busy ? "Saving…" : message}</p>
    <dialog className="m-auto max-w-md rounded-2xl p-6" ref={dialog}><h3 className="font-bold">Remove project access?</h3><p className="mt-2 text-sm">This account will lose access to this project. You can invite them again later.</p><div className="mt-4 flex gap-3"><button className="sp-button" onClick={() => { dialog.current?.close(); setRemoveUser(null); }}>Keep access</button><button className="sp-button" disabled={busy} onClick={() => perform(async () => { if (removeUser) await request(`projects/${projectId}/members/${removeUser}`, "DELETE"); dialog.current?.close(); setRemoveUser(null); await load(); setMessage("Project access removed."); })}>Remove access</button></div></dialog>
  </section>;
}
