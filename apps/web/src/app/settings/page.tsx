"use client";

import Link from "next/link";
import { ProviderSettings } from "@/components/ProviderSettings";
import { ProviderUsage } from "@/components/ProviderUsage";

export default function SettingsPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <div className="sp-page-heading flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="sp-eyebrow">Workspace configuration</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight sm:text-3xl">Settings &amp; integrations</h1>
          <p className="mt-1 text-sm text-slate-600">
            Configure Scrapingdog &amp; Gemini credentials for live web research and review credit usage caps.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link className="sp-button sp-button--sm" href="/dashboard">
            Dashboard
          </Link>
          <Link className="sp-button sp-button--sm" href="/account">
            Account &amp; Activity
          </Link>
        </div>
      </div>

      <div className="mt-6 space-y-6">
        <ProviderSettings />
        <ProviderUsage />
      </div>
    </div>
  );
}
