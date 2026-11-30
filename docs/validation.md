# Validation and evidence boundaries

[Back to the project](../README.md)

## Latest local checks

Recorded for the current hackathon build before repository publication on 1 December 2026, Asia/Kolkata.

| Check | Result |
| --- | --- |
| API unit and integration suite | 170 passed |
| Frontend request-stream suite | 5 passed |
| Frontend ESLint | Passed |
| Production build including TypeScript | Passed |
| Python structural lint on recently changed paths | Passed for F/E9 checks; a full backend style-lint pass is not claimed |

The Actions badge reflects remote CI independently. Automated tests use isolated storage and blank provider keys. They do not demonstrate live supplier correctness.

## Hosted deployment

Verified on **1 December 2026**, Asia/Kolkata:

- [SourcePilot frontend](https://sourcepilot-olive.vercel.app) on Vercel, with the Next.js app rooted at `apps/web`.
- Render Docker API in Singapore, with Supabase Auth and Postgres configured.
- **11/11 read-only deployment smoke checks passed** using `tools/smoke-deployment.py`: the home, login and sample pages; configured API and gateway health; unauthenticated private-route rejection on both services; allowed and rejected CORS origins; and rejected cross-site writes versus same-origin login requirements.
- The public benchmark returned three labelled offline purchasing plans through the deployed API gateway.
- The owner reported completing browser testing after deployment. This report is separate from the automated smoke checks and the earlier signed-in evaluation below.

The free Render service sleeps when idle. Health flags establish that provider credentials are configured; they do not validate current provider quotas, supplier data, or a new research run. The deployment checks do not establish load capacity, uptime or recovery guarantees.

## Live-provider evaluation

| Dataset | Observed outcome |
| --- | --- |
| Sensor prototype | 10 offers, 3 plans, approximately 74 seconds. |
| Power and voltage | 7 offers, 1 incompatible candidate, 3 plans, approximately 151 seconds. A scrape timed out. |
| Lab equipment and pack sizes | 8 offers, 2 incompatible candidates, a conditional over-budget result, approximately 88 seconds. |
| Authenticated DHT22 rerun | 5 offers and 3 saved plans with verification warnings. |

These four datasets produced 30 offer records, not 30 distinct suppliers. The timing observations are not a comparison against a measured manual procurement baseline.

Two synthetic quotation examples went through the real Gemini API. In one, 2 × ₹100 with exclusive 18% GST reconciled to ₹236, against a printed ₹295 total: a ₹59 discrepancy. The inclusive-tax example reconciled to ₹236 with no discrepancy. These synthetic inputs are arithmetic checks, not vendor quotations.

## Authenticated workflow checks

The normal signed-in path exercised requirement review, saved projects, stale-revision rejection, research idempotency, persisted event reconnect, quotation confirmation, CSV export and zero-extra-scrape rescue. A 10% price perturbation preserved original offer prices.

The later prototype case also reproduced and repaired a stale-revision issue after offer decisions. Approving, restoring or removing an offer now saves the decision and regenerated plans together. The actual bulk-removal UI was exercised, and a fresh read retained all three plans without a stale-revision failure. The rejected 30-pin board did not enter the selected cart.

Private account records, raw request logs, credentials and internal QA artifacts are deliberately excluded from the public repository. Public screenshots illustrate the UI and saved outcomes; they do not expose a shared buyer workspace for visitors.

## What the evidence does not establish

- Global lowest market price or complete supplier coverage.
- Guaranteed stock quantity, shipping, GST correctness or seller legitimacy.
- A production deployment's load capacity, uptime or backup recovery.
- Current full multi-user/approver-role validation across real accounts.
- A measured labour-saving percentage, customer traction, revenue or regulatory compliance.

Treat incomplete, over-budget and needs-verification plans according to their labels. Purchasing decisions require buyer review.
