\# SourcePilot — Codex Agent Instructions



\## Repository Structure

\- `apps/api`: Python 3.13 + FastAPI + OR-Tools CP-SAT + SQLAlchemy async + Scrapingdog + Gemini (`google-genai`).

\- `apps/web`: Next.js 16.4 (App Router, Turbopack) + React 19 + TypeScript + Tailwind CSS v4 + Recharts + Lucide icons.



\## Windows Commands (PowerShell)

\- Always use `npm.cmd` / `npx.cmd` instead of `npm` / `npx` in `apps/web` (PowerShell execution policy blocks `.ps1` shims).

\- Frontend verify: `npm.cmd run lint` and `npm.cmd run build` (Cwd: `apps/web`).

\- Backend verify: `.\\.venv\\Scripts\\python.exe -m pytest -v` (Cwd: `apps/api`).



\## Non-Negotiable Architecture Rules

1\. \*\*Deterministic Math Only:\*\* Never let an LLM calculate prices, taxes, shipping, or totals. Keep all arithmetic in `Decimal`/integer paise (`apps/api/app/normalisation/landed\_cost.py`, `apps/api/app/optimiser/solver.py`, `apps/api/app/quotation/auditor.py`).

2\. \*\*Zero Fabrication:\*\* Never replace failed Scrapingdog calls, unknown stock, or missing shipping charges with fake values or `0`. Keep unknowns explicit.

3\. \*\*Next.js 16 Cache Components:\*\* Any client component using `useParams()` or `useSearchParams()` must stay wrapped inside `<Suspense>`.

4\. \*\*Accessible Markup:\*\* Use semantic `<table>` with sticky headers, native `<dialog>` for modals (`showModal()`), and `<label htmlFor=...>` on all form controls.
