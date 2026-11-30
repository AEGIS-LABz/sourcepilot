# SourcePilot operations and release recovery

Last reviewed: 30 November 2026. This runbook describes release and recovery procedures; it does **not** assert that a production restore, load test or remote CI run has occurred.

## Owners and release record

Assign a named release operator and incident owner before exposing the service to buyers. For every release, retain the application commit or source archive checksum, API dependency manifest, web package lock, build identifiers, migration list, environment-variable names, validation results and prior known-good release. Keep credentials in the hosting secret store rather than the release record.

The repository includes `.github/workflows/ci.yml` for pushes and pull requests. Its Actions page is the source of truth for remote results. The workflow uses read-only repository permissions, pinned official action revisions and separate Windows API/web jobs. Production credentials are not required by these checks.

## Pre-release validation

From `apps/api`, run:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

From `apps/web`, run:

```powershell
npm.cmd ci
npm.cmd run lint
npm.cmd run build
```

CI creates a Python 3.13 virtual environment and installs `.[dev]` from `apps/api/pyproject.toml`; the frontend uses Node 24 and `package-lock.json`. Python dependencies currently use ranges: capture the resolved environment in each release and introduce a reviewed Python lockfile before claiming reproducible dependency resolution. Keep the production environment isolated from the test database and leave live provider keys unset during tests.

Before promotion, use approved test accounts in staging to exercise login, recovery, owner isolation, new request/import review, save/reload, mocked or explicitly budgeted research, disconnect/resume, concurrent requirement edits, selected-plan export, draft edits/reapproval and sign-out. Test at desktop and 320/390px mobile widths. A green build does not replace these authenticated journey checks.

## Configuration and migration sequence

1. Set `APP_ENV=production` and `AUTH_MODE=supabase` for production. Local guest mode is development/test only. Configure API `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`, and matching web `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. Never place a service-role key or provider secret in `NEXT_PUBLIC_*`.
2. Set the web's private `API_INTERNAL_URL` and public HTTPS `APP_ORIGIN`; configure `CORS_ORIGINS` and Supabase Auth allowed redirect URLs for that origin. Keep the API private behind the web gateway when the hosting layout permits it.
3. Set provider keys only on the API. Confirm the server run and daily credit caps; begin with a small live-research budget. Cancellation may not reverse charges for requests already dispatched. Reserved-credit telemetry is a conservative spending control, not an authoritative provider invoice.
4. Inspect migration SQL under `supabase/migrations` and compare with the target project's migration history. Rehearse in a separate staging project. Confirm the backup/recovery point before applying each additive production migration.
5. Apply database additions first, then deploy API and web versions compatible with those additions. Preserve old columns/RPCs until the rollback window closes. Inspect grants, invoker/definer behavior and RLS policies on new tables/functions; run Supabase advisors and verify two-owner isolation.
6. Check application health, authenticated `/api/v1/ready`, a safe write/read-back in the test project, and dependency reachability. `/api/v1/ready` verifies the session and a database project read; `/api/v1/health` reports configuration. Neither endpoint proves that a live provider request will succeed.

Do not deploy the old and new worker implementations concurrently while changing research persistence semantics. Drain or cancel existing in-flight jobs and record their state before switching workers. Prefer staged promotion with a small buyer cohort and observe errors/credit usage before expanding.

## Application rollback

1. Stop promoting the failing release. Disable new research at the ingress or remove the provider key from the failing deployment if spending/data integrity is affected. Preserve job/event records and logs for diagnosis.
2. Route traffic back to the recorded known-good **compatible API and web pair**, using the hosting provider's previous release mechanism or retained build artifacts. Rebuild only from the recorded source and lockfiles if artifacts are unavailable.
3. Keep additive schema changes in place when the previous app remains compatible. Do not drop tables, rewrite buyer data or reverse an RLS migration as a routine application rollback. Use a reviewed forward fix when compatibility or ownership would be compromised.
4. Check login, a read-only project, source/evidence visibility, selected-plan export and ownership isolation before reopening writes. Reconcile pending research and reservations; do not automatically replay charged work.
5. Record the incident, version switch, affected runs and any data repair needed. If previous code contains the audited financial/security defects, restrict use and deploy a corrected forward release rather than restoring unsafe behavior.

This procedure requires a retained known-good artifact and an operator-controlled traffic switch. Neither a provider-specific rollback nor a production traffic switch has been performed during this implementation.

## Backup and restore drill

Define recovery point and recovery time targets with the buyer/organisation; do not assume a backup schedule or paid recovery feature from the account's name. Confirm the actual Supabase plan, retention, latest successful backup and restore permissions. Supabase database backups do not include Storage object contents; if SourcePilot later stores uploads/screenshots there, include a separate object-backup procedure. See [Supabase database backup guidance](https://supabase.com/docs/guides/platform/backups).

For a rehearsal:

1. Choose a backup/recovery point and create an isolated restore target with no live web traffic. Follow the current provider [backup and restore procedure](https://supabase.com/docs/guides/platform/migrating-within-supabase/backup-restore); verify its commands against the installed CLI's `--help` before executing them. Do not run destructive restore SQL against the live project.
2. Restore the database and required configuration using secure operator credentials. Preserve ownership/auth identities and review all functions, triggers, grants and RLS policies. Configure the restore target's Auth redirects separately; do not point production users to it during verification.
3. Compare counts and representative records for projects, requirements/offers/evidence, optimisation history, research runs/events, credit ledger and action approval versions. Verify that approval identity, timestamp, plan revision and draft revision survive.
4. Sign in with two approved test identities and verify each can read only its authorised records. Run deterministic total checks against stored fixtures and test a stale-revision rejection. Ensure restored pending research does not redispatch paid work without an explicit retry decision.
5. Record elapsed restore time, backup timestamp, newest recoverable event, discrepancies and sign-off. Only then plan a controlled production recovery, including a write freeze and reconciliation of changes newer than the recovery point.

For local development SQLite, stop the local API before copying its database, or use SQLite's supported backup API. Keep the backup outside the active working path; test restoration into a different file and run owner/workflow checks against it. Do not substitute local SQLite backups for the live Supabase data backup.

**Status:** these are documented procedures. No production backup was created, no restore drill was executed and no retention/RPO/RTO guarantee was verified as part of this work.

## Monitoring and incident triage

Collect request and research-run identifiers, route/status/duration, solver status/duration, project revision conflicts, failed saves, stream reconnects, queued/running job age, provider endpoint/status, conservative reserved credits and confirmed successful-call credits. Redact bearer/cookie/provider credentials, uploaded document contents and buyer PII from logs. Use internal identifiers rather than email addresses in routine metrics.

Track p50/p95 API and solve latency, Auth/PostgREST error rates, research completion/interrupt rates, stale-result rejections, daily reservations versus provider account usage, and decision readiness counts. Establish a baseline before claiming sub-second end-to-end performance. Configure practical alerts for auth/storage outages, sustained 5xx rates, old running jobs and near-cap spending; thresholds should be owned and tuned to measured traffic.

For a buyer reporting an incorrect plan, retain the selected immutable run, inputs, matching decisions and evidence timestamps. Recompute with deterministic code; never ask an LLM to repair totals. For a provider incident, keep unavailable data explicit and present retry/confirmation paths. For suspected access leakage, disable affected routes, preserve evidence, revoke affected sessions using the provider-supported procedure and review policies before reopening.
