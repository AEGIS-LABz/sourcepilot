"""Resilient Async Scrapingdog API Client.

Implements bounded concurrency, query deduplication, TTL-aware in-memory caching,
per-endpoint credit tracking, exponential backoff, domain circuit breakers, and
zero-fabrication error handling.
"""

import asyncio
import hashlib
import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlparse

import httpx

from app.config import get_settings
from app.security.guards import redact_provider_secrets


# Conservative published Scrapingdog rates. Account-specific billing may differ.
ENDPOINT_CREDITS = {
    "/google": 5,
    "/google_goto": 0,
    "/google_shopping": 10,
    "/google_immersive_product": 10,
    "/scrape_static": 1,
    "/scrape_dynamic": 5,
    "/scrape_premium": 10,
    "/scrape_dynamic_premium": 25,
    "/scrape_geotargeted": 10,
    "/amazon/search": 1,
    "/amazon/product": 1,
    "/amazon/offers": 5,
    "/flipkart/search": 5,
    "/flipkart/product": 5,
    "/google_maps": 5,
    "/google_maps/places": 5,
    "/google_maps/reviews": 10,
    "/screenshot": 5,
    "/account": 0,
}


def estimate_request_credits(credit_key: str, params: Dict[str, Any]) -> int:
    cost = ENDPOINT_CREDITS.get(credit_key, 1)
    if credit_key.startswith("/scrape_") and params.get("country"):
        # Geotargeting is billed at 10 credits even without JS/premium flags.
        cost = max(cost, ENDPOINT_CREDITS["/scrape_geotargeted"])
    return cost


@dataclass
class CacheEntry:
    value: Any
    expires_at: float
    endpoint: str


@dataclass
class UsageEvent:
    endpoint: str
    query_or_url: str
    query_hash: str
    http_status: Optional[int]
    success: bool
    cache_hit: bool
    credits_charged: int
    latency_ms: int
    error_message: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    def __post_init__(self):
        self.query_or_url = redact_provider_secrets(self.query_or_url)
        if self.error_message:
            self.error_message = redact_provider_secrets(self.error_message)


class ScrapingdogCreditBudgetExceeded(RuntimeError):
    """Raised when a research run reaches its configured credit cap."""


class ScrapingdogClient:
    """Async Scrapingdog API wrapper with circuit breakers, caching, and telemetry."""

    def __init__(self, credit_budget: Optional[int] = None) -> None:
        self.settings = get_settings()
        self.api_key = self.settings.scrapingdog_api_key.strip()
        self.base_url = self.settings.scrapingdog_base_url.rstrip("/")
        self.credit_budget = min(max(0, credit_budget if credit_budget is not None else self.settings.scrapingdog_run_credit_budget), self.settings.scrapingdog_run_credit_budget)
        self._credit_lock = asyncio.Lock()
        # Conservative attempted-credit limit includes requests whose charge is unknown.
        self.credits_reserved = 0
        self.before_dispatch = None
        self.after_dispatch = None
        self._semaphore = asyncio.Semaphore(self.settings.scrapingdog_max_concurrency)
        self._cache: Dict[str, CacheEntry] = {}
        self._inflight: Dict[str, asyncio.Future[Any]] = {}
        self._domain_failures: Dict[str, int] = defaultdict(int)
        self._circuit_open_until: Dict[str, float] = {}
        self.credits_consumed: int = 0
        self.cache_hits: int = 0
        self.usage_logs: List[UsageEvent] = []

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key)

    def _hash_key(self, endpoint: str, params: Dict[str, Any]) -> str:
        safe = {k: v for k, v in sorted(params.items()) if k != "api_key"}
        raw = f"{endpoint}:{safe}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def _is_circuit_open(self, target_domain: str) -> bool:
        until = self._circuit_open_until.get(target_domain, 0.0)
        if time.time() < until:
            return True
        if until and time.time() >= until:
            self._circuit_open_until.pop(target_domain, None)
            self._domain_failures[target_domain] = 0
        return False

    def _record_domain_failure(self, target_domain: str) -> None:
        self._domain_failures[target_domain] += 1
        if self._domain_failures[target_domain] >= 3:
            # Trip circuit breaker for 120 seconds
            self._circuit_open_until[target_domain] = time.time() + 120.0

    def _record_domain_success(self, target_domain: str) -> None:
        self._domain_failures[target_domain] = 0

    async def get_account_info(self) -> Dict[str, Any]:
        """Check live Scrapingdog account credit balance and concurrency quota (0 credits)."""
        if not self.api_key:
            return {
                "configured": False,
                "credits_remaining": None,
                "concurrency_limit": None,
                "note": "SCRAPINGDOG_API_KEY not configured",
            }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{self.base_url}/account", params={"api_key": self.api_key}
                )
                if resp.status_code == 200:
                    data = resp.json()
                    credits_remaining = next(
                        (
                            int(data[k])
                            for k in (
                                "remainingApiCredits",
                                "credits_remaining",
                                "credits_left",
                                "requestLeft",
                                "credits",
                            )
                            if isinstance(data.get(k), (int, float))
                        ),
                        None,
                    )
                    req_limit = data.get("requestLimit") if isinstance(data.get("requestLimit"), (int, float)) else None
                    req_used = data.get("requestUsed") if isinstance(data.get("requestUsed"), (int, float)) else None
                    if credits_remaining is None and req_limit is not None and req_used is not None:
                        credits_remaining = max(0, int(req_limit) - int(req_used))
                    concurrency_limit = next(
                        (
                            int(data[k])
                            for k in (
                                "concurrency_limit",
                                "concurrencyLimit",
                                "concurrency",
                                "maxConcurrency",
                                "threadCount",
                            )
                            if isinstance(data.get(k), (int, float))
                        ),
                        None,
                    )
                    return {
                        "configured": True,
                        "credits_remaining": credits_remaining,
                        "concurrency_limit": concurrency_limit,
                        "request_limit": int(req_limit) if req_limit is not None else None,
                        "request_used": int(req_used) if req_used is not None else None,
                        "pack": data.get("pack"),
                        "validity_days": data.get("validity"),
                        "note": "Live account quota from Scrapingdog /account",
                    }
                return {
                    "configured": True,
                    "credits_remaining": None,
                    "concurrency_limit": None,
                    "note": f"/account returned HTTP {resp.status_code}",
                }
        except Exception as exc:
            return {
                "configured": True,
                "credits_remaining": None,
                "concurrency_limit": None,
                "note": f"/account check failed ({type(exc).__name__})",
            }

    async def _request(
        self,
        path: str,
        params: Dict[str, Any],
        credit_key: str,
        ttl_seconds: int = 21600,
        target_domain: str = "scrapingdog",
        expect_json: bool = True,
        expect_bytes: bool = False,
    ) -> Tuple[Optional[Any], UsageEvent]:
        if not self.api_key:
            ev = UsageEvent(
                endpoint=path,
                query_or_url=str(params.get("query") or params.get("url") or params.get("asin") or path),
                query_hash=self._hash_key(path, params),
                http_status=None,
                success=False,
                cache_hit=False,
                credits_charged=0,
                latency_ms=0,
                error_message="SCRAPINGDOG_API_KEY is missing.",
            )
            self.usage_logs.append(ev)
            return None, ev

        cache_key = self._hash_key(credit_key, params)
        now = time.time()
        cached = self._cache.get(cache_key)
        if cached and cached.expires_at > now:
            self.cache_hits += 1
            ev = UsageEvent(
                endpoint=path,
                query_or_url=str(params.get("query") or params.get("url") or params.get("asin") or path),
                query_hash=cache_key,
                http_status=200,
                success=True,
                cache_hit=True,
                credits_charged=0,
                latency_ms=0,
            )
            self.usage_logs.append(ev)
            return cached.value, ev

        if self._is_circuit_open(target_domain):
            ev = UsageEvent(
                endpoint=path,
                query_or_url=str(params.get("url") or params.get("query") or path),
                query_hash=cache_key,
                http_status=None,
                success=False,
                cache_hit=False,
                credits_charged=0,
                latency_ms=0,
                error_message=f"Circuit breaker open for {target_domain}",
            )
            self.usage_logs.append(ev)
            return None, ev

        estimated_cost = estimate_request_credits(credit_key, params)
        # Deduplicate concurrent identical requests
        if cache_key in self._inflight:
            return await asyncio.shield(self._inflight[cache_key])

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._inflight[cache_key] = fut

        req_params = {**params, "api_key": self.api_key}
        t0 = time.perf_counter()
        last_err: Optional[str] = None
        last_status: Optional[int] = None

        try:
            async with self._semaphore:
                for attempt in range(3):
                    reservation = None
                    async with self._credit_lock:
                        if self.credits_reserved + estimated_cost > self.credit_budget:
                            raise ScrapingdogCreditBudgetExceeded(
                                f"Run credit limit ({self.credit_budget}) reached; {self.credits_reserved} credits reserved for dispatched requests."
                            )
                        self.credits_reserved += estimated_cost
                        if self.before_dispatch and estimated_cost:
                            reservation = await self.before_dispatch(estimated_cost)
                    confirmed_charge = None
                    succeeded = False
                    try:
                        async with httpx.AsyncClient(
                            timeout=self.settings.scrapingdog_request_timeout_s
                        ) as client:
                            resp = await client.get(f"{self.base_url}{path}", params=req_params)
                            last_status = resp.status_code

                            if resp.status_code == 200:
                                self.credits_consumed += estimated_cost
                                if expect_bytes:
                                    data = resp.content
                                    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                                        raise ValueError("Screenshot provider returned invalid PNG data")
                                else:
                                    data = resp.json() if expect_json else resp.text
                                latency_ms = int((time.perf_counter() - t0) * 1000)
                                self._record_domain_success(target_domain)
                                self._cache[cache_key] = CacheEntry(
                                    value=data,
                                    expires_at=time.time() + ttl_seconds,
                                    endpoint=path,
                                )
                                ev = UsageEvent(
                                    endpoint=path,
                                    query_or_url=str(
                                        params.get("query") or params.get("url") or params.get("asin") or path
                                    ),
                                    query_hash=cache_key,
                                    http_status=200,
                                    success=True,
                                    cache_hit=False,
                                    credits_charged=estimated_cost,
                                    latency_ms=latency_ms,
                                )
                                self.usage_logs.append(ev)
                                succeeded = True
                                fut.set_result((data, ev))
                                return data, ev

                            if resp.status_code in {402, 403}:
                                last_err = f"HTTP {resp.status_code}: access or credit limit"
                                break

                            last_err = f"HTTP {resp.status_code}"
                    except Exception as exc:
                        last_err = f"Provider response unavailable ({type(exc).__name__})"
                    finally:
                        if reservation and self.after_dispatch:
                            # HTTP 200 proves success, not an account-specific invoice.
                            await self.after_dispatch(reservation, confirmed_charge, "success_estimated" if succeeded else "unconfirmed")

                    if attempt < 2:
                        await asyncio.sleep(0.5 * (2**attempt))

            self._record_domain_failure(target_domain)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            ev = UsageEvent(
                endpoint=path,
                query_or_url=str(params.get("query") or params.get("url") or params.get("asin") or path),
                query_hash=cache_key,
                http_status=last_status,
                success=False,
                cache_hit=False,
                credits_charged=0,  # No successful charge confirmed; dispatch reservation is retained.
                latency_ms=latency_ms,
                error_message=last_err,
            )
            self.usage_logs.append(ev)
            fut.set_result((None, ev))
            return None, ev
        finally:
            if not fut.done():
                fut.set_result((None, UsageEvent(endpoint=path,
                    query_or_url=str(params.get("query") or params.get("url") or path),
                    query_hash=cache_key, http_status=None, success=False, cache_hit=False,
                    credits_charged=0, latency_ms=int((time.perf_counter() - t0) * 1000),
                    error_message="Request cancelled or credit reservation unavailable")))
            self._inflight.pop(cache_key, None)

    async def screenshot(self, url: str) -> Tuple[Optional[bytes], UsageEvent]:
        from app.security.guards import validate_public_url

        url = validate_public_url(url)
        return await self._request(
            "/screenshot", {"url": url, "format": "png", "fullPage": "true"},
            credit_key="/screenshot", target_domain=urlparse(url).hostname or "unknown",
            expect_json=False, expect_bytes=True,
        )

    async def google_maps(self, query: str) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        return await self._request(
            "/google_maps", {"query": query, "country": "in", "domain": "google.co.in"},
            credit_key="/google_maps", target_domain="maps.google.co.in",
        )

    async def google_search(
        self, query: str, country: str = "in", domain: str = "google.co.in", page: int = 0
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        return await self._request(
            "/google",
            {"query": query, "country": country, "domain": domain, "page": page},
            credit_key="/google",
            ttl_seconds=21600,
            target_domain="google.co.in",
            expect_json=True,
        )

    async def google_shopping(
        self, query: str, country: str = "in", domain: str = "google.co.in", page: int = 0
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        return await self._request(
            "/google_shopping",
            {"query": query, "country": country, "domain": domain, "page": page},
            credit_key="/google_shopping",
            ttl_seconds=21600,
            target_domain="shopping.google.co.in",
            expect_json=True,
        )

    async def scrape_url(
        self,
        url: str,
        dynamic: bool = False,
        markdown: bool = False,
        premium: bool = False,
        country: str = "in",
    ) -> Tuple[Optional[str], UsageEvent]:
        from app.security.guards import validate_public_url
        url = validate_public_url(url)
        dom = urlparse(url).hostname or "unknown"
        if dynamic and premium:
            ck = "/scrape_dynamic_premium"
        elif premium:
            ck = "/scrape_premium"
        elif dynamic:
            ck = "/scrape_dynamic"
        else:
            ck = "/scrape_static"

        params = {
            "url": url,
            "dynamic": "true" if dynamic else "false",
            "markdown": "true" if markdown else "false",
            "premium": "true" if premium else "false",
            "country": country,
        }
        return await self._request(
            "/scrape",
            params,
            credit_key=ck,
            ttl_seconds=21600,
            target_domain=dom,
            expect_json=False,
        )

    async def amazon_search(
        self, query: str, domain: str = "in", page: int = 1
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        return await self._request(
            "/amazon/search",
            {"query": query, "domain": domain, "page": page},
            credit_key="/amazon/search",
            ttl_seconds=21600,
            target_domain="amazon.in",
            expect_json=True,
        )

    async def amazon_product(
        self, asin: str, domain: str = "in"
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        return await self._request(
            "/amazon/product",
            {"asin": asin, "domain": domain},
            credit_key="/amazon/product",
            ttl_seconds=21600,
            target_domain="amazon.in",
            expect_json=True,
        )

    async def amazon_offers(
        self, asin: str, domain: str = "in"
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        return await self._request(
            "/amazon/offers",
            {"asin": asin, "domain": domain},
            credit_key="/amazon/offers",
            ttl_seconds=21600,
            target_domain="amazon.in",
            expect_json=True,
        )

    async def google_goto(self, goto_url: str) -> Tuple[Optional[str], UsageEvent]:
        """Resolve a google_goto_link redirect URL to its final public page URL (0 credits)."""
        from app.security.guards import SecurityValidationError, validate_public_url

        goto_url = validate_public_url(goto_url, resolve_dns=False)
        raw, ev = await self._request(
            "/google_goto",
            {"url": goto_url},
            credit_key="/google_goto",
            ttl_seconds=21600,
            target_domain="google.co.in",
            expect_json=False,
        )
        if not raw or not ev.success:
            return None, ev
        resolved: Optional[str] = None
        if isinstance(raw, dict):
            resolved = raw.get("redirect_url") or raw.get("resolved_url") or raw.get("url")
        elif isinstance(raw, str):
            text = raw.strip()
            if text.startswith("{"):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        resolved = parsed.get("redirect_url") or parsed.get("resolved_url") or parsed.get("url")
                except Exception:
                    resolved = None
            elif text.startswith(("http://", "https://")):
                resolved = text.splitlines()[0].strip()
        if not resolved:
            return None, ev
        try:
            return validate_public_url(str(resolved), resolve_dns=False), ev
        except SecurityValidationError:
            return None, ev

    async def google_immersive_product(
        self,
        page_token: str,
        country: str = "in",
        language: str = "en",
        stores: bool = False,
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        """Fetch multi-merchant store comparisons via /google_immersive_product (10 credits)."""
        params: Dict[str, Any] = {
            "page_token": page_token,
            "country": country,
            "language": language,
        }
        if stores:
            params["stores"] = "true"
        return await self._request(
            "/google_immersive_product",
            params,
            credit_key="/google_immersive_product",
            ttl_seconds=21600,
            target_domain="shopping.google.co.in",
            expect_json=True,
        )

    async def flipkart_search(self, query: str) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        """Search Flipkart India; reserve the published 5-credit maximum."""
        target_url = f"https://www.flipkart.com/search?q={quote_plus(query.strip())}"
        return await self._request(
            "/flipkart/search",
            {"url": target_url},
            credit_key="/flipkart/search",
            ttl_seconds=21600,
            target_domain="flipkart.com",
            expect_json=True,
        )

    async def flipkart_product(self, url: str) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        """Fetch Flipkart product details via /flipkart/product (1 credit)."""
        from app.security.guards import validate_public_url

        safe_url = validate_public_url(url, resolve_dns=False)
        return await self._request(
            "/flipkart/product",
            {"url": safe_url},
            credit_key="/flipkart/product",
            ttl_seconds=21600,
            target_domain="flipkart.com",
            expect_json=True,
        )

    async def google_maps_places(
        self,
        data_id: Optional[str] = None,
        place_id: Optional[str] = None,
        country: str = "in",
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        """Fetch full business profile via /google_maps/places (5 credits)."""
        params: Dict[str, Any] = {"country": country}
        if data_id:
            params["data_id"] = data_id
        elif place_id:
            params["place_id"] = place_id
        else:
            raise ValueError("Either data_id or place_id is required for /google_maps/places")
        return await self._request(
            "/google_maps/places",
            params,
            credit_key="/google_maps/places",
            ttl_seconds=21600,
            target_domain="maps.google.co.in",
            expect_json=True,
        )

    async def google_maps_reviews(
        self,
        data_id: str,
        results: int = 5,
        sort_by: str = "qualityScore",
    ) -> Tuple[Optional[Dict[str, Any]], UsageEvent]:
        """Fetch Google Maps business reviews via /google_maps/reviews (10 credits)."""
        return await self._request(
            "/google_maps/reviews",
            {"data_id": data_id, "language": "en", "results": max(1, min(20, results)), "sort_by": sort_by},
            credit_key="/google_maps/reviews",
            ttl_seconds=21600,
            target_domain="maps.google.co.in",
            expect_json=True,
        )
