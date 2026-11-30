# Scrapingdog integration

[Back to the project](../README.md)

## From requirement to purchasing evidence

1. Build queries from the reviewed requirement and mandatory specifications.
2. Discover candidate distributor and marketplace listings.
3. Resolve wrapped search URLs and remove duplicates.
4. Retrieve product information through a dedicated marketplace API or page scraping.
5. Parse the response into a common offer model with source evidence.
6. Validate quantities and specifications before comparing purchasing plans.

Scrapingdog supplies retrieval and search capabilities. SourcePilot supplies the domain interpretation and purchasing logic. A retrieved listing does not automatically establish supplier legitimacy, stock depth or tax compliance.

## Implemented endpoints

| Endpoint | Trigger | Application use |
| --- | --- | --- |
| `/google` | Requirement discovery | India-localised organic search for product and distributor URLs. |
| `/google_goto` | A wrapped Google result link | Destination resolution before retrieval. |
| `/scrape` | Distributor product/policy page | Static retrieval first, with conditional dynamic or premium fallback. |
| `/amazon/search` | Marketplace discovery | Candidate ASINs/listings. |
| `/amazon/product` | Selected Amazon candidate | Structured product information. |
| `/amazon/offers` | Deeper eligible Amazon lookup | Additional seller offers. |
| `/flipkart/search` | Marketplace discovery | Candidate listings. |
| `/flipkart/product` | Selected Flipkart candidate | Structured product information. |
| `/google_shopping` | Sparse results or deeper research | Additional product candidates and product tokens. |
| `/google_immersive_product` | Eligible product token | Additional merchant listings. |
| `/google_maps` | Buyer-requested local discovery/seller investigation | Business candidates. |
| `/google_maps/places` | Selected Maps candidate | Business details. |
| `/google_maps/reviews` | Eligible business identifier | Reviews for buyer inspection. |
| `/screenshot` | Buyer-requested proof capture | Visual snapshot of a source listing. |
| `/account` | Account checks | Balance and concurrency information. |

Not every run calls every endpoint. Shopify JSON endpoints can be retrieved through `/scrape` where a supplier supports that path. Policy corroboration is conditional deeper research.

## Code tour

| Code | Responsibility |
| --- | --- |
| [client.py](../apps/api/app/scrapingdog/client.py) | HTTP calls, endpoint estimates, caching, retries, concurrency and events. |
| [budget.py](../apps/api/app/scrapingdog/budget.py) | Durable allowance reservations around provider calls. |
| [coordinator.py](../apps/api/app/research/coordinator.py) | Query routing, discovery, fallbacks, deduplication and progress. |
| [suppliers.py](../apps/api/app/adapters/suppliers.py) | HTML/JSON-LD and marketplace response extraction. |
| [jobs.py](../apps/api/app/research/jobs.py) | Persisted research, automatic solving and revision-safe promotion. |
| [routes.py](../apps/api/app/api/v1/routes.py) | Buyer-facing research, Maps utilities and proof capture. |

Example application-level call:

```python
results, event = await client.google_search(
    "60/40 solder wire 500g India",
    country="in",
    domain="google.co.in",
)
```

The server loads credentials from its environment. The browser uses SourcePilot's same-origin gateway, not the provider secret.

## A recorded live run

The original sensor-prototype evaluation returned ten offer records for three requirements in approximately 74 seconds.

| Requests | Count |
| --- | ---: |
| Google Search | 6 |
| Wrapped-link resolution | 44 |
| Amazon search/product | 6 |
| Flipkart search/product | 6 |
| Supplier-page scraping | 9 |
| Total | 71 |

These are request counts, not product counts. A later prototype request returned 13 offers from 74 calls and is pictured in the README. The runs are separate observations.

## Cost and reliability boundaries

- Apply run and daily allowances before provider calls.
- Match concurrency to the provider account limit.
- Use cached responses and deduplicate source URLs.
- Prefer static retrieval and request deeper research conditionally.
- Record failures, fallbacks and event progress rather than substituting invented values.
- Keep keys out of logs and redact credential-bearing returned URLs.
- Treat credit totals as estimates unless established by provider billing. Request options, geotargeting and account-specific charging can affect cost.

Re-solving saved offers does not require new retrieval. API rates are intentionally not reproduced as a universal fixed pricing table.

Provider references: [Scrapingdog documentation](https://www.scrapingdog.com/documentation/), [Google Search](https://www.scrapingdog.com/documentation/google-search-api/), [Shopping](https://www.scrapingdog.com/documentation/google-shopping-api/), [Immersive Product](https://www.scrapingdog.com/documentation/google-immersive-product-api/).
