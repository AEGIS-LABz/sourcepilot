"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { UserRound } from "lucide-react";
import { authConfigured, createClient } from "@/lib/supabase/client";

export function AccountMenu({ onNavigate, current = false }: { onNavigate?: () => void; current?: boolean } = {}) {
  const [email, setEmail] = useState<string | null>(null);
  useEffect(() => {
    if (!authConfigured) return;
    const supabase = createClient(); let active = true;
    supabase.auth.getUser().then(({ data }) => { if (active) setEmail(data.user?.email ?? null); }).catch(() => { if (active) setEmail(null); });
    const { data } = supabase.auth.onAuthStateChange((_event, session) => setEmail(session?.user.email ?? null));
    return () => { active = false; data.subscription.unsubscribe(); };
  }, []);
  const initial = email?.trim().charAt(0).toUpperCase();
  return <Link onClick={onNavigate} aria-current={current ? "page" : undefined}
    className="sp-nav-link inline-flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900"
    href={email ? "/account" : "/login"} title={email ?? "Sign in"}>
    {initial
      ? <span aria-hidden="true" className="grid h-7 w-7 place-items-center rounded-full bg-teal-100 text-xs font-bold text-teal-900 ring-1 ring-teal-200">{initial}</span>
      : <UserRound className="h-4 w-4" aria-hidden="true" />}
    <span>{email ? "My account" : "Sign in"}</span>
  </Link>;
}
