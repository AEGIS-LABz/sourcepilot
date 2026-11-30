"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, ShieldCheck } from "lucide-react";
import { authConfigured, createClient } from "@/lib/supabase/client";
import { safeNext } from "@/lib/supabase/redirect";
import { BrandLogo } from "@/components/BrandLogo";

function initialErrorMessage(code: string | null): string {
  if (code === "confirmation") {
    return "That confirmation link expired or was opened on a different host/browser. Request a fresh link and open it in this same browser.";
  }
  if (code === "not-configured") {
    return "Supabase authentication is not configured in apps/web/.env.local.";
  }
  return "";
}

function LoginForm() {
  const params = useSearchParams();
  const [mode, setMode] = useState<"signin" | "signup" | "reset">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState(initialErrorMessage(params.get("error")));
  const [signedInEmail, setSignedInEmail] = useState<string | null>(null);
  const [loopbackPort, setLoopbackPort] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => {
      if (active && window.location.hostname === "127.0.0.1") {
        setLoopbackPort(window.location.port || "3000");
      }
    });
    if (!authConfigured) {
      return () => {
        active = false;
      };
    }
    createClient()
      .auth.getUser()
      .then(({ data }) => {
        if (active && data.user?.email) {
          setSignedInEmail(data.user.email);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  function enterWorkspace() {
    // A new document discards redirects prefetched before the authentication change.
    window.location.assign(new URL(safeNext(params.get("next")), window.location.origin).href);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const supabase = createClient();
      if (mode === "signin") {
        const { error: signInErr } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
        if (signInErr) throw signInErr;
        enterWorkspace();
      } else if (mode === "signup") {
        const { data, error: signUpErr } = await supabase.auth.signUp({
          email: email.trim(),
          password,
          options: {
            data: { full_name: name.trim() },
            emailRedirectTo: `${window.location.origin}/auth/callback?next=${encodeURIComponent(safeNext(params.get("next")))}`,
          },
        });
        if (signUpErr) throw signUpErr;
        if (data.session) enterWorkspace();
        else setMessage("Check your inbox to confirm your email, then return here to sign in. Open the link in this browser.");
      } else {
        const { error: resetErr } = await supabase.auth.resetPasswordForEmail(email.trim(), {
          redirectTo: `${window.location.origin}/auth/callback?next=/account`,
        });
        if (resetErr) throw resetErr;
        setMessage("If that email has an account, a recovery link is on its way. Open it in this browser, then set a new password on Account.");
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Unable to complete sign-in. Try again.";
      setError(
        msg.toLowerCase().includes("failed to fetch")
          ? "Could not reach Supabase Auth. Check your internet connection and NEXT_PUBLIC_SUPABASE_URL."
          : msg
      );
    } finally {
      setBusy(false);
    }
  }

  function switchMode(value: typeof mode) {
    setMode(value);
    setError("");
    setMessage("");
    setPassword("");
  }

  async function resendConfirmation() {
    const emailInput = document.getElementById("login-email") as HTMLInputElement | null;
    if (!emailInput?.reportValidity()) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const { error: resendErr } = await createClient().auth.resend({
        type: "signup",
        email: email.trim(),
        options: {
          emailRedirectTo: `${window.location.origin}/auth/callback?next=${encodeURIComponent(safeNext(params.get("next")))}`,
        },
      });
      if (resendErr) throw resendErr;
      setMessage("If your account is awaiting confirmation, a fresh link is on its way. Open it in this browser.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not resend confirmation. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const showResend =
    params.get("error") === "confirmation" ||
    (mode === "signup" && !!message) ||
    error.toLowerCase().includes("confirm");

  return (
    <div className="mx-auto grid max-w-5xl items-start gap-10 px-4 py-10 sm:px-6 lg:grid-cols-2 lg:gap-14 lg:py-20">
      <section className="sp-card p-6 shadow-[var(--shadow-raised)] sm:p-8" aria-labelledby="login-title">
        <h1 id="login-title" className="text-2xl font-bold tracking-tight">
          {mode === "signup" ? "Create your account" : mode === "reset" ? "Reset your password" : "Welcome back"}
        </h1>
        <p className="mt-2 text-sm text-slate-500">
          {mode === "signup"
            ? "Use your work email to start sourcing."
            : mode === "reset"
            ? "We’ll send a recovery link to your email."
            : "Sign in to continue your procurement work."}
        </p>

        {signedInEmail && (
          <div className="mt-4 rounded-xl border border-teal-200 bg-teal-50 p-4 text-sm text-teal-950">
            <p className="font-semibold">Already signed in as {signedInEmail}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <button type="button" className="sp-button bg-teal-700 text-white" onClick={enterWorkspace}>
                Continue to Workspace
              </button>
              <Link className="sp-button bg-white" href="/settings">
                Settings
              </Link>
            </div>
          </div>
        )}

        {loopbackPort && (
          <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            Localhost tip: Supabase session cookies and confirmation links are bound to the exact hostname. Open{" "}
            <a className="font-semibold underline" href={`http://localhost:${loopbackPort}/login`}>
              http://localhost:{loopbackPort}/login
            </a>{" "}
            consistently if redirects fail on 127.0.0.1.
          </p>
        )}

        {!authConfigured && (
          <p role="alert" className="mt-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
            Login is not configured. Set the Supabase project URL and publishable key for this app.
          </p>
        )}

        <form onSubmit={submit} className="mt-6 space-y-4">
          {mode === "signup" && (
            <div>
              <label className="text-sm font-semibold" htmlFor="signup-name">Full name</label>
              <input id="signup-name" className="sp-input" autoComplete="name" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} disabled={busy} required />
            </div>
          )}
          <div>
            <label className="text-sm font-semibold" htmlFor="login-email">Email</label>
            <input id="login-email" className="sp-input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} disabled={busy} required />
          </div>
          {mode !== "reset" && (
            <div>
              <label className="text-sm font-semibold" htmlFor="login-password">Password</label>
              <input
                id="login-password"
                className="sp-input"
                type={showPassword ? "text" : "password"}
                autoComplete={mode === "signup" ? "new-password" : "current-password"}
                minLength={mode === "signup" ? 12 : undefined}
                maxLength={200}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={busy}
                required
              />
              <button
                type="button"
                className="min-h-11 text-sm font-semibold text-teal-800"
                aria-pressed={showPassword}
                aria-controls="login-password"
                disabled={busy}
                onClick={() => setShowPassword(!showPassword)}
              >
                {showPassword ? "Hide password" : "Show password"}
              </button>
              {mode === "signup" && <p className="mt-1 text-xs text-slate-500">Use at least 12 characters.</p>}
            </div>
          )}
          {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          {message && <p role="status" className="rounded-lg bg-teal-50 p-3 text-sm text-teal-900">{message}</p>}
          <button className="sp-button sp-button--primary w-full" type="submit" disabled={busy || !authConfigured}>
            {busy ? "Please wait…" : mode === "signup" ? "Create Account" : mode === "reset" ? "Send Recovery Link" : "Sign In"}
          </button>
        </form>

        {showResend && (
          <button className="sp-button mt-3 w-full" disabled={busy || !authConfigured || !email.trim()} onClick={resendConfirmation}>
            Resend Confirmation Email
          </button>
        )}

        <div className="mt-5 flex flex-wrap justify-between gap-3 text-sm">
          <button className="min-h-11 font-semibold text-teal-800 hover:underline" onClick={() => switchMode(mode === "signin" ? "signup" : "signin")} disabled={busy}>
            {mode === "signin" ? "Create an account" : "Back to sign in"}
          </button>
          {mode === "signin" && (
            <button className="min-h-11 text-slate-600 hover:underline" onClick={() => switchMode("reset")} disabled={busy}>
              Forgot password?
            </button>
          )}
        </div>
      </section>
      <div className="sp-auth-brand rounded-2xl p-6 text-white sm:p-8">
        <div className="mb-6"><BrandLogo size={40} inverse /></div>
        <div className="sp-pill sp-pill--brand">
          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
          Your procurement workspace
        </div>
        <h2 className="mt-4 text-3xl font-semibold tracking-tight text-white">
          Every decision.
          <br />
          Saved to your account.
        </h2>
        <p className="mt-5 max-w-md leading-relaxed text-teal-100">
          Keep requirements, supplier evidence, purchasing plans and approved drafts together.
        </p>
        <ul className="mt-6 space-y-3 text-sm text-teal-50">
          {["Research and quotations persist across sessions", "Project access is checked in the API and database", "Activity records follow edits, solves and approvals"].map(item =>
            <li key={item} className="flex items-start gap-2.5"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-teal-300" aria-hidden="true" />{item}</li>)}
        </ul>
        <Link href="/" className="mt-6 inline-flex min-h-11 items-center text-sm font-semibold text-teal-100 hover:underline">
          ← Back to SourcePilot
        </Link>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="mx-auto max-w-5xl p-8" aria-busy="true">Loading sign in…</div>}>
      <LoginForm />
    </Suspense>
  );
}
