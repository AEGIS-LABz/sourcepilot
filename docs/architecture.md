# SourcePilot architecture

[Back to the project](../README.md)

## Boundaries

| Layer | Responsibility | Code |
| --- | --- | --- |
| Next.js workspace | Reviewed requirements, offers, purchasing plans, evidence and exports | `apps/web/src` |
| Same-origin gateway | Authenticated API, download and SSE forwarding without bearer URLs | `apps/web/src/app/api/procurement` |
| FastAPI | Validation, project access and workflow endpoints | `apps/api/app/api/v1` |
| Extraction | Gemini structure and deterministic document/CSV fallbacks | `apps/api/app/agents` |
| Scrapingdog research | Search, retrieval, fallbacks, caching, allowances and progress | `apps/api/app/research`, `apps/api/app/scrapingdog` |
| Supplier adapters | HTML/JSON-LD and marketplace response parsing | `apps/api/app/adapters` |
| Matching and normalisation | Specification gates, explicit quantity bases, tax splits and paise | `apps/api/app/matching`, `apps/api/app/normalisation` |
| Optimisation | CP-SAT purchasing strategies and diagnosis | `apps/api/app/optimiser` |
| Persistence | Authenticated Supabase workspaces and isolated local tests | `apps/api/app/db` |

## Research and decision flow

```mermaid
sequenceDiagram
    actor Buyer
    participant Web as Next.js workspace
    participant API as FastAPI
    participant SD as Scrapingdog
    participant Engine as Matching and CP-SAT
    participant DB as Supabase
    Buyer->>Web: Review requirements and constraints
    Web->>API: Start bounded research
    API->>DB: Create revision-bound research run
    API->>SD: Discover and retrieve candidates
    SD-->>API: Structured data or page HTML
    API->>DB: Persist progress events
    API-->>Web: SSE research progress
    API->>Engine: Normalise offers and reject hard conflicts
    Engine-->>API: Plans or infeasibility diagnosis
    API->>DB: Atomically save research and plans
    Web->>API: Read saved result
    API-->>Web: Offers, plans, evidence and warnings
    Buyer->>Web: Review decision and export
```

## Important invariants

- AI parses and drafts. Decimal/integer-paise code computes financial totals.
- A priced pack must have an explicit compatible quantity basis. Missing grams/metres per pack cannot become an assumed one-unit quantity.
- Hard specification conflicts stay excluded. Unknown information requires review.
- Live shipping contributes to known costs only when its evidence meets the verification policy. Unknown charges remain explicit.
- Solver optimality is conditional on captured offers and modelled constraints. Strategies may be unavailable or collapse to similar carts.
- Plans bind to input revisions. Offer approval/removal/restoration regenerates and saves the decision and plan together. Stale clients cannot overwrite newer inputs.
- Scrapingdog/Gemini keys remain server-side. Research failures do not create fabricated offers.
- A buyer reviews purchasing actions. The application does not autonomously send supplier messages or place orders.

## Research recovery

Progress events have persistent sequence IDs. Duplicate starts can reuse an idempotency key. A reconnect resumes saved progress, and outdated research cannot replace newer project inputs. Cancellation cannot refund calls already dispatched to a provider.

## Limits

The current solver uses whole-number quantities. Ambiguous or fractional pack contents that cannot be represented in the chosen unit require review or a smaller whole-number unit. Supplier pages can omit relevant specifications and change after retrieval. Missing evidence can therefore result in a partial or infeasible plan.

The code includes local and cloud persistence paths. Validate auth roles, migrations, production origins, load and recovery on the actual deployment. See [validation](validation.md), [Scrapingdog integration](scrapingdog.md) and [operations](operations.md).
