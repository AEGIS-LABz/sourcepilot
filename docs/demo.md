# A judge's guide to SourcePilot

[Back to the project](../README.md)

**[Open SourcePilot](https://sourcepilot-olive.vercel.app)** · **[Explore the public sample](https://sourcepilot-olive.vercel.app/sample)**

The hosted app uses Vercel, Render and Supabase. Sign in for saved requests and live research. The public sample is an offline benchmark. The free Render backend can take longer to respond after inactivity; open the app before presenting.

## The 30-second explanation

SourcePilot uses Scrapingdog to discover suppliers and retrieve product information. It converts the results into comparable offers, checks specifications and quantities, and computes purchasing plans under the buyer's constraints. Source evidence and unresolved information travel with the result.

The initial B2B use case is electronics buying for engineering teams, labs and makerspaces. Supplier discovery is only the beginning: the buyer needs the correct pack quantities, a cart and an explanation of what still needs confirmation.

## Two-minute walkthrough

| Time | Screen | What to demonstrate |
| --- | --- | --- |
| 0:00–0:20 | Requirements | Quantities, units, budget and the 38-pin ESP32 specification. |
| 0:20–0:45 | Research activity | Scrapingdog endpoint usage, elapsed time, failures and estimated credits. |
| 0:45–1:10 | Offers & rejections | A source-linked offer and a 30-pin variant rejected by the hard gate. |
| 1:10–1:40 | Plans & carts | Purchasing quantities and the trade-off between known cost and supplier consolidation. |
| 1:40–2:00 | Buyer action | Remove an offer, inspect automatically refreshed plans, or export the selected allocation. |

Open a completed run before presenting. A fresh scan spends provider credits and can take minutes. Label saved research as saved research. Public `/sample` data is an offline benchmark, not a new live search. Do not expose environment files or credential-bearing network details.

## Paste-ready requests

### Small sensor request

```text
I need 2 DHT22 temperature and humidity sensors.
Budget: ₹2,000. Maximum suppliers: 2.
A GST invoice is required.
```

### Robotics prototype

```text
We need 3 ESP32 development boards with 38 pins,
5 HC-SR04 ultrasonic sensors and 2 DHT22 sensors.
Budget: ₹5,000. Maximum suppliers: 3.
A GST invoice is required.
```

### Quantity normalisation

```text
Our workshop needs 500 grams of 60/40 solder wire
and 20 metres of heat-shrink tubing with a 5 mm diameter.
Budget: ₹8,000. Maximum suppliers: 2.
A GST invoice is required.
```

Review the extracted quantities and hard specifications before starting research. These requests demonstrate the workflow; their results are not guaranteed supplier quotations.

## Three-person presenter split

| Presenter | Owns | Explain confidently |
| --- | --- | --- |
| Product and B2B workflow | Buyer problem and discovery | Target customer, query creation, supplier discovery and what the buyer reviews. |
| Retrieval and evidence | Scrapingdog integration | Search JSON versus page HTML, supplier adapters, source timestamps, missing data and quantity bases. |
| Decisions and reliability | Optimisation and operations | Integer-paise money, CP-SAT, credit allowances, caching, revisions and safe failure behaviour. |

Every member should know that Scrapingdog retrieves source information, Gemini structures input, and deterministic code computes the purchasing quantities and totals.

## Questions worth preparing for

**What did you build beyond API calls?** The orchestration, common offer model, source evidence, specification gates, quantity normalisation and purchasing decision workflow.

**Can it guarantee the cheapest price anywhere?** Optimality is conditional on the offers captured and constraints modelled. Supplier coverage and confirmation still matter.

**What happens if a scrape fails?** The run records the failure and bounded fallbacks may run. Missing data remains missing; no invented offer fills the gap.

**How is this B2B?** The decision includes pack sizes, minimum orders, pricing tiers, supplier limits, tax/invoice information and a purchasing handoff, with explicit buyer review.

**What remains?** A customer pilot, hosted load and recovery checks, continued supplier-data validation and broader access-role testing.
