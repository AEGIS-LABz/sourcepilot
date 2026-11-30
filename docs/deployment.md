# SourcePilot Deployment & Custom Domain Guide

This guide covers deploying **SourcePilot** with **Supabase** (Auth + Postgres/RLS), **Render** (FastAPI + OR-Tools CP-SAT backend), and **Vercel** (Next.js App Router + Same-Origin Gateway frontend).

The current hackathon deployment is **[sourcepilot-olive.vercel.app](https://sourcepilot-olive.vercel.app)**. Its read-only deployment smoke checks passed on 1 December 2026. See [validation scope](validation.md#hosted-deployment) for exactly what was checked.

## Repository locations and deployment constraints

| Component | Files / setting |
| --- | --- |
| Backend | `apps/api/app/main.py`, `apps/api/pyproject.toml`, `apps/api/Dockerfile` |
| Render Blueprint | Root `render.yaml`; Docker context is the repository root, not `apps/api`, because the Dockerfile uses root-relative COPY paths. |
| Frontend | `apps/web/package.json`, `apps/web/next.config.ts`, `apps/web/vercel.json`; Vercel Root Directory **apps/web**, framework **Next.js**, Node **24.x**. |
| API gateway | `apps/web/src/app/api/procurement/[...path]/route.ts`; browser calls remain same-origin. |
| Templates | `.env.example`, `apps/web/.env.example`; no real credentials belong in either. |
| Database | Apply only missing versioned files under `supabase/migrations`, in chronological order. Do not replay the duplicate convenience SQL files. |

The selected Blueprint uses **free Render compute** for the hackathon. Free services sleep when idle and can restart; this is a demo deployment, not an uptime guarantee. Persisted research survives browser reconnects, but the in-process research worker is not a durable job queue across a service restart. Use an always-on plan and a durable worker before promising uninterrupted production research.

Uploads in the web app are limited to 4 MB, with a 4,400,000-byte total gateway body cap, to fit Vercel's default request limit. Larger files require a different upload path or an explicitly enabled paid-platform capability. The gateway streams SSE on Node with a 300-second invocation allowance; EventSource reconnects and forwards Last-Event-ID to resume persisted events. Research itself runs in the Render process.

Set `APP_ORIGIN` only for Vercel **Production**, to the canonical production HTTPS origin. Preview deployments derive the origin from their own request host; do not assign the production origin to Preview. Use an account/project-scoped CORS regex and Supabase redirect wildcard, never a blanket rule for all `vercel.app` sites.

## 1. Architecture Boundaries in Production

- All browser API requests travel through the Next.js same-origin gateway (`/api/procurement/api/v1/*`) to `API_INTERNAL_URL`.
- Never place `SCRAPINGDOG_API_KEY`, `GEMINI_API_KEY`, or any database password in `NEXT_PUBLIC_*` environment variables.
- Production **must** run with `APP_ENV=production` and `AUTH_MODE=supabase` (`local` mode is rejected outside `development`/`test`).

## 2. Database & Auth (Supabase)

1. Apply all versioned SQL migrations in `supabase/migrations/` in chronological order to your Supabase Postgres project.
2. Verify Row-Level Security (RLS) is enabled across all 17 `sourcepilot_*` tables and run Supabase Security Advisor.
3. In **Supabase → Authentication → URL Configuration**:
   - Set **Site URL** to your production HTTPS origin (for example `https://app.yourdomain.com`).
   - Add **Redirect URLs**:
     - `https://app.yourdomain.com/auth/callback`
     - `https://app.yourdomain.com/auth/callback?next=/dashboard`
     - `https://app.yourdomain.com/auth/callback?next=/account`
     - Keep `http://localhost:3000/auth/callback` only for local dev.

## 3. Backend Hosting (Render via `render.yaml` / Docker)

1. Connect the repository to Render using [`render.yaml`](../render.yaml) (uses [`apps/api/Dockerfile`](../apps/api/Dockerfile) on Python 3.13).
2. Set environment secrets in Render:
   - `APP_ENV=production`
   - `AUTH_MODE=supabase`
   - `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`
   - `SCRAPINGDOG_API_KEY` and `GEMINI_API_KEY`
   - `CORS_ORIGINS=https://app.yourdomain.com`
   - Optional `CORS_ORIGIN_REGEX` anchored to your project and Vercel account, for example `^https://sourcepilot(?:-[a-z0-9-]+)?-YOUR-TEAM\.vercel\.app$`.
3. Verify `GET https://<api-host>/api/v1/health` returns `{"status": "ok", "auth_configured": true, ...}`.

## 4. Frontend Hosting (Vercel)

1. Import the repository into Vercel with **Root Directory** set to `apps/web`.
2. Configure environment variables:
   - `NEXT_PUBLIC_SUPABASE_URL`
   - `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`
   - `API_INTERNAL_URL=https://<api-host>` (server-only, used by the Next.js gateway)
   - `APP_ORIGIN=https://app.yourdomain.com` (must match the public origin browsers visit)
3. Deploy and verify `/`, `/sample`, `/login`, and authenticated `/dashboard` -> `/api/v1/ready`.

## 5. Custom Domain DNS

- **Frontend (`app.yourdomain.com`):** Add the custom domain in Vercel and point a `CNAME` record from `app` to `cname.vercel-dns.com` (or Vercel's project-specific target).
- **Backend (`api.yourdomain.com`, optional):** Add the custom domain in Render and update `API_INTERNAL_URL` on Vercel to `https://api.yourdomain.com`.
- After switching domains, update `APP_ORIGIN` (Vercel), `CORS_ORIGINS` (Render), and Supabase Auth **Site URL** / **Redirect URLs** so cookie/origin checks and PKCE callbacks match.

## 6. Verify the release

After both deployments are ready, run from the repository root:

```powershell
python tools/smoke-deployment.py --web-url https://YOUR-VERCEL-HOST --api-url https://YOUR-RENDER-HOST
```

This read-only check verifies public pages, configured health through both the API and gateway, unauthenticated isolation, CORS and origin protection. It does not start billable research or claim to validate a signed-in session.

Complete the authenticated release checks in the live browser:

1. Sign in and load Dashboard. A verified `/api/v1/ready` response must report reachable storage.
2. Preview a small text request, confirm units/specifications, save it, and reload to prove persistence.
3. Start one budgeted live research request. In Research activity, confirm actual provider calls and events arrive incrementally.
4. Disconnect/reconnect or reload during the run. Confirm saved events resume and no duplicate research is started.
5. Inspect offers and plans, change a saved offer decision, and export the selected cart.
6. Sign out and confirm private pages redirect to login and private API calls return 401.

Add the canonical frontend URL to the repository About/homepage and README only after the relevant live checks pass. Record any untested authenticated or provider flow explicitly.
