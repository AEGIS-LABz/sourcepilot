# SourcePilot web workspace

Next.js App Router, React, TypeScript, Tailwind and Recharts.

See the [project README](../../README.md), [authentication setup](../../docs/supabase-auth.md) and [architecture](../../docs/architecture.md).

Use Node 24. Copy `.env.example` to `.env.local` and configure your own Supabase project. From this directory:

```powershell
npm.cmd ci
npm.cmd run dev
```

Verification: `npm.cmd test`, `npm.cmd run lint`, `npm.cmd run build`.

Provider keys belong on the API, never in the web client.
