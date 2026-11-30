# Security policy

SourcePilot is a hackathon MVP. A passing test suite does not establish production security or procurement compliance.

## Reporting a vulnerability

Use GitHub private vulnerability reporting if it is available on this repository. Otherwise, contact [@playxgaming](https://github.com/playxgaming) to arrange a private report. A public issue may request a private channel but must not include credentials, session tokens, personal data, exploitable account details or private quotations.

Include the affected commit, a minimal synthetic reproduction, expected access boundary and observed impact. Do not access other users' data or run destructive or high-volume tests.

## Deployment responsibilities

Keep provider credentials on the API, retain RLS and revision checks, and configure allowed origins and authentication redirects. Never put a service-role key or provider secret in frontend environment variables.

Live research spends provider credits. Use explicit allowances, verify account limits and inspect failures before retrying. Rotate exposed credentials rather than relying on later redaction alone.

Read the [deployment guide](docs/deployment.md) and [operations runbook](docs/operations.md) before exposing an instance to buyers.
