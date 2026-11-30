# SourcePilot Deployment & Custom Domain Guide

This guide covers deploying **SourcePilot** with **Supabase** (Auth + Postgres/RLS), **Render** (FastAPI + OR-Tools CP-SAT backend), and **Vercel** (Next.js App Router + Same-Origin Gateway frontend).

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
   - Optional `CORS_ORIGIN_REGEX=https://.*\\.vercel\\.app` if testing Vercel preview URLs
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
