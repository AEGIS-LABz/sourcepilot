# Authentication and saved workspaces

Use your own Supabase project. This public repository contains no configured buyer account, provider key or shared workspace.

## Setup

1. Create a Supabase project and retain its project URL and publishable key.
2. Apply the SQL files in `supabase/migrations/` in filename order to that project using your reviewed Supabase migration workflow. The migrations include revisions, research events, credit reservations, collaboration and purchasing handoff.
3. Verify RLS and the resulting policies before granting access to buyers.
4. In Authentication URL Configuration, set the site URL and allowed `/auth/callback` URLs for your local or hosted frontend. Local development normally uses `http://localhost:3000`.
5. Configure `.env` and `apps/web/.env.local` as below, then start the API and web app.
6. Register and sign in through `/login`. Open confirmation/recovery links in the browser that began the flow where PKCE requires it.

## Environment variables

| API `.env` | Value |
| --- | --- |
| `AUTH_MODE` | `supabase` |
| `SUPABASE_URL` | Your project URL |
| `SUPABASE_PUBLISHABLE_KEY` | Your publishable key |
| `SCRAPINGDOG_API_KEY` | Your server-side provider key for live research |
| `GEMINI_API_KEY` | Your server-side extraction provider key |

| Web `.env.local` | Value |
| --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | Same project URL |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Same publishable key |
| `API_INTERNAL_URL` | `http://127.0.0.1:8000` locally |
| `APP_ORIGIN` | `http://localhost:3000` locally |

Never expose a service-role key or provider credential through `NEXT_PUBLIC_*`.

## Access boundaries

The Next.js same-origin gateway forwards the signed-in buyer's bearer to FastAPI. FastAPI verifies the user with Supabase Auth and the repository uses that identity for PostgREST requests, subject to RLS and project roles. There is no shared guest fallback when cloud authentication fails.

Requirement and offer decisions carry input revisions. Derived plans are saved against the committed inputs; stale results are rejected. Offer decisions and their regenerated plans are saved through an atomic RPC. Research events persist so a reconnect can resume progress.

`AUTH_MODE=local` is for API-only development and tests, and is rejected outside development/test. The frontend still requires login for private workspaces. The homepage and read-only `/sample` benchmark can be explored without signing in.

## Verification before hosting

Test owner isolation, invited buyer/reviewer/approver permissions, sign-in/out, confirmation and recovery, refresh/reconnect, exports, stale edits and origin checks on the actual deployment. Run Supabase advisors and a backup/recovery exercise. Repository tests and prior local sign-in checks do not replace deployment validation.

See [deployment](deployment.md), [operations](operations.md), and the official [Supabase SSR guide](https://supabase.com/docs/guides/auth/server-side/creating-a-client).
