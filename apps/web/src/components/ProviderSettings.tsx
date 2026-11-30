"use client";

import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, KeyRound, RefreshCw, ShieldCheck, Sparkles, XCircle } from "lucide-react";
import {
  getIntegrationSettings,
  testGeminiIntegration,
  testScrapingdogIntegration,
  updateIntegrationSettings,
  type IntegrationSettings,
} from "@/lib/api";

export function ProviderSettings() {
  const [settings, setSettings] = useState<IntegrationSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testingGemini, setTestingGemini] = useState(false);
  const [sdKey, setSdKey] = useState("");
  const [gemKey, setGemKey] = useState("");
  const [gemModel, setGemModel] = useState("gemini-3.8-flash");
  const [runCap, setRunCap] = useState("1500");
  const [dailyCap, setDailyCap] = useState("15000");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [testResult, setTestResult] = useState("");
  const [geminiResult, setGeminiResult] = useState("");

  useEffect(() => {
    let active = true;
    getIntegrationSettings()
      .then((data) => {
        if (!active) return;
        setSettings(data);
        setGemModel(data.llm_model || "gemini-3.8-flash");
        setRunCap(String(data.scrapingdog_run_credit_budget));
        setDailyCap(String(data.scrapingdog_daily_credit_budget));
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : "Could not load integration settings.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleSave(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    setTestResult("");
    setGeminiResult("");
    try {
      const payload: Parameters<typeof updateIntegrationSettings>[0] = {};
      if (sdKey.trim()) payload.scrapingdog_api_key = sdKey.trim();
      if (gemKey.trim()) payload.gemini_api_key = gemKey.trim();
      if (gemModel.trim()) payload.gemini_model = gemModel.trim();
      const parsedRun = Number(runCap);
      const parsedDaily = Number(dailyCap);
      if (Number.isInteger(parsedRun) && parsedRun >= 1) payload.scrapingdog_run_credit_budget = parsedRun;
      if (Number.isInteger(parsedDaily) && parsedDaily >= 1) payload.scrapingdog_daily_credit_budget = parsedDaily;

      const updated = await updateIntegrationSettings(payload);
      setSettings(updated);
      setGemModel(updated.llm_model);
      setSdKey("");
      setGemKey("");
      setNotice("Saved server-side settings to .env and reloaded FastAPI configuration immediately.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save integration settings.");
    } finally {
      setSaving(false);
    }
  }

  async function handleClearKey(kind: "scrapingdog" | "gemini") {
    setSaving(true);
    setError("");
    setNotice("");
    setTestResult("");
    setGeminiResult("");
    try {
      const updated = await updateIntegrationSettings(
        kind === "scrapingdog" ? { clear_scrapingdog_key: true } : { clear_gemini_key: true }
      );
      setSettings(updated);
      setNotice(`${kind === "scrapingdog" ? "Scrapingdog" : "Gemini"} API key cleared from server configuration.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not clear key.");
    } finally {
      setSaving(false);
    }
  }

  async function handleTestScrapingdog() {
    setTesting(true);
    setError("");
    setTestResult("");
    try {
      const res = await testScrapingdogIntegration();
      if (res.ok) {
        const acct = res.account;
        const parts = [
          `Credits remaining: ${acct.credits_remaining != null ? acct.credits_remaining.toLocaleString("en-IN") : "Unknown"}`,
          acct.request_limit != null ? `Plan limit: ${acct.request_limit.toLocaleString("en-IN")}` : null,
          acct.request_used != null ? `Used: ${acct.request_used.toLocaleString("en-IN")}` : null,
          `Concurrency: ${acct.concurrency_limit ?? "Unknown"}`,
          acct.pack ? `Pack: ${acct.pack}` : null,
        ].filter(Boolean);
        setTestResult(`Connected! ${parts.join(" · ")} (0 credits used for this check).`);
      } else {
        setError(res.account.note || "Scrapingdog responded without account quota details.");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Scrapingdog test request failed.");
    } finally {
      setTesting(false);
    }
  }

  async function handleTestGemini() {
    setTestingGemini(true);
    setError("");
    setGeminiResult("");
    try {
      const res = await testGeminiIntegration();
      if (res.ok) {
        setGeminiResult(res.note);
      } else {
        setError(res.note || "Gemini test check failed.");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Gemini test request failed.");
    } finally {
      setTestingGemini(false);
    }
  }

  if (loading) {
    return <div aria-busy="true" className="sp-card space-y-4 p-6"><div className="sp-skeleton h-5 w-56" /><div className="grid gap-3 sm:grid-cols-2"><div className="sp-skeleton h-20" /><div className="sp-skeleton h-20" /></div><div className="sp-skeleton h-11" /></div>;
  }

  const providers = settings ? [
    { name: "Scrapingdog", role: "Live web research", ok: settings.scrapingdog_configured, detail: settings.scrapingdog_configured ? `Key ${settings.scrapingdog_key_hint ?? "configured"}` : "Not configured · offline demo only", okLabel: "Connected", offLabel: "Missing key", offPill: "sp-pill--warn" },
    { name: `Gemini · ${settings.llm_model}`, role: "Requirement & quotation parsing", ok: settings.llm_configured, detail: settings.llm_configured ? `Key ${settings.llm_key_hint ?? "configured"}` : "Deterministic parser fallback in use", okLabel: "Connected", offLabel: "Fallback", offPill: "sp-pill--neutral" },
  ] : [];

  return (
    <section className="sp-card p-5 sm:p-6" aria-labelledby="integrations-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="integrations-heading" className="flex items-center gap-2 text-lg font-bold text-slate-900">
            <KeyRound className="h-5 w-5 text-teal-700" aria-hidden="true" />
            API providers
          </h2>
          <p className="mt-1 max-w-2xl text-sm text-slate-600">
            Keys are stored server-side only, never in browser bundles or URLs, and are never displayed back after saving.
          </p>
        </div>
      </div>

      {providers.length > 0 && <dl className="mt-4 grid gap-3 sm:grid-cols-2">
        {providers.map(provider => (
          <div key={provider.name} className={`flex items-start justify-between gap-3 rounded-xl border p-3.5 ${provider.ok ? "border-emerald-200 bg-emerald-50/40" : "border-slate-200 bg-slate-50/60"}`}>
            <div className="flex items-start gap-2.5 min-w-0">
              {provider.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />}
              <div className="min-w-0">
                <dt className="text-sm font-semibold text-slate-900">{provider.name}</dt>
                <dd className="text-xs text-slate-500">{provider.role}</dd>
                <dd className="mt-1 font-mono text-xs text-slate-700">{provider.detail}</dd>
              </div>
            </div>
            <span className={`sp-pill shrink-0 ${provider.ok ? "sp-pill--ok" : provider.offPill}`}><span className="sp-dot" aria-hidden="true" />{provider.ok ? provider.okLabel : provider.offLabel}</span>
          </div>
        ))}
      </dl>}

      <div className="mt-4 space-y-2.5">
        {error && <p role="alert" className="sp-callout sp-callout--danger">{error}</p>}
        {notice && <p role="status" className="sp-callout sp-callout--ok">{notice}</p>}
        {testResult && <p role="status" className="sp-callout sp-callout--ok font-medium">{testResult}</p>}
        {geminiResult && <p role="status" className="sp-callout sp-callout--ok font-medium">{geminiResult}</p>}
      </div>

      {settings && !settings.allow_local_key_update && (
        <div className="sp-callout mt-4 flex items-start gap-2 bg-slate-50 text-slate-700">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-teal-700" aria-hidden="true" />
          <span>
            Running in <strong>{settings.app_env}</strong> mode. For production security, API keys must be set in your hosting provider&apos;s secret manager (Render/Vercel/container env vars).
          </span>
        </div>
      )}

      <form onSubmit={handleSave} className="mt-6 space-y-6">
        <fieldset className="space-y-4">
          <legend className="text-sm font-bold text-slate-900">Credentials</legend>
          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <label htmlFor="setting-scrapingdog-key" className="text-sm font-semibold text-slate-800">Scrapingdog API key</label>
              <input id="setting-scrapingdog-key" type="password" autoComplete="off" className="sp-input font-mono" disabled={saving || !settings?.allow_local_key_update} value={sdKey} onChange={(e) => setSdKey(e.target.value)}
                placeholder={settings?.scrapingdog_configured ? `Configured (${settings.scrapingdog_key_hint}) — enter new key to replace` : "Paste your Scrapingdog API key"} />
              {settings?.scrapingdog_configured && settings.allow_local_key_update && (
                <button type="button" disabled={saving} onClick={() => handleClearKey("scrapingdog")} className="sp-button sp-button--sm sp-button--danger mt-2">Remove saved Scrapingdog key</button>
              )}
            </div>
            <div>
              <label htmlFor="setting-gemini-key" className="text-sm font-semibold text-slate-800">Google Gemini API key <span className="font-normal text-slate-500">(optional)</span></label>
              <input id="setting-gemini-key" type="password" autoComplete="off" className="sp-input font-mono" disabled={saving || !settings?.allow_local_key_update} value={gemKey} onChange={(e) => setGemKey(e.target.value)}
                placeholder={settings?.llm_configured ? `Configured (${settings.llm_key_hint}) — enter new key to replace` : "Optional — deterministic parser works offline"} />
              {settings?.llm_configured && settings.allow_local_key_update && (
                <button type="button" disabled={saving} onClick={() => handleClearKey("gemini")} className="sp-button sp-button--sm sp-button--danger mt-2">Remove saved Gemini key</button>
              )}
              <div className="mt-3">
                <label htmlFor="setting-gemini-model" className="text-xs font-semibold text-slate-700">Gemini model ID</label>
                <input id="setting-gemini-model" type="text" className="sp-input font-mono text-xs" disabled={saving || !settings?.allow_local_key_update} value={gemModel} onChange={(e) => setGemModel(e.target.value)} placeholder="gemini-2.5-flash" />
              </div>
            </div>
          </div>
        </fieldset>

        <div className="border-t border-slate-100 pt-5"><fieldset className="space-y-4">
          <legend className="text-sm font-bold text-slate-900">Credit caps</legend>
          <div className="grid gap-5 sm:grid-cols-2">
            <div>
              <label htmlFor="setting-run-budget" className="text-sm font-semibold text-slate-800">Per-run Scrapingdog credit cap</label>
              <input id="setting-run-budget" type="number" min={1} max={10000} className="sp-input tabular-nums" disabled={saving || !settings?.allow_local_key_update} value={runCap} onChange={(e) => setRunCap(e.target.value)} />
              <p className="mt-1 text-xs text-slate-500">Research stops before a single run exceeds this.</p>
            </div>
            <div>
              <label htmlFor="setting-daily-budget" className="text-sm font-semibold text-slate-800">Daily per-buyer credit cap</label>
              <input id="setting-daily-budget" type="number" min={1} max={100000} className="sp-input tabular-nums" disabled={saving || !settings?.allow_local_key_update} value={dailyCap} onChange={(e) => setDailyCap(e.target.value)} />
              <p className="mt-1 text-xs text-slate-500">Shared across all of a buyer&apos;s projects each day.</p>
            </div>
          </div>
        </fieldset></div>

        <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-5">
          {settings?.allow_local_key_update && (
            <button type="submit" disabled={saving} className="sp-button sp-button--primary">
              {saving ? "Saving…" : "Save API settings"}
            </button>
          )}
          <button type="button" disabled={testing || !settings?.scrapingdog_configured} onClick={handleTestScrapingdog} className="sp-button">
            <RefreshCw className={`h-3.5 w-3.5 ${testing ? "animate-spin" : ""}`} aria-hidden="true" />
            {testing ? "Testing /account…" : "Test Scrapingdog connection · 0 credits"}
          </button>
          <button type="button" disabled={testingGemini || !settings?.llm_configured} onClick={handleTestGemini} className="sp-button">
            <Sparkles className={`h-3.5 w-3.5 ${testingGemini ? "animate-pulse" : ""}`} aria-hidden="true" />
            {testingGemini ? "Testing Gemini…" : "Test Gemini connection"}
          </button>
        </div>
      </form>
    </section>
  );
}
