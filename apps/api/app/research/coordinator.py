"""Bounded Scrapingdog Research Orchestrator & SSE Event Streamer."""

import asyncio
import json
import time
import uuid
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from app.adapters.suppliers import (
    canonical_domain,
    corroborate_supplier_policy_html,
    get_supplier_profile,
    parse_amazon_offers_to_offers,
    parse_amazon_product_to_offer,
    parse_flipkart_product_to_offer,
    parse_immersive_product_to_offers,
    parse_product_html_to_offer,
    parse_shopify_json_to_offer,
    shopify_json_url,
)
from app.matching.equivalence import evaluate_product_match
from app.normalisation.landed_cost import normalise_offer_pricing
from app.schemas import (
    MatchStatus,
    NormalizedOffer,
    ProductMatchResult,
    ProjectConstraints,
    RequirementSpec,
    ScrapingdogTelemetrySummary,
)
from app.scrapingdog.client import (
    ScrapingdogClient,
    ScrapingdogCreditBudgetExceeded,
)
from app.security.guards import SecurityValidationError, validate_public_url, redact_provider_secrets


PRIORITY_INDIAN_DOMAINS = (
    "robu.in",
    "robocraze.com",
    "electronicscomp.com",
    "robokits.co.in",
    "in.element14.com",
    "digikey.in",
    "amazon.in",
)

DISTRIBUTOR_PREMIUM_DOMAINS = {"in.element14.com", "digikey.in", "mouser.in"}


def build_discovery_queries(req: RequirementSpec) -> List[Tuple[str, str]]:
    """Build targeted search queries without hitting limits unnecessarily."""
    base = req.mpn or f"{req.brand or ''} {req.model_number or ''} {req.item_name}".strip()
    base = " ".join(base.split())

    q1 = f'"{base}" (site:robu.in OR site:robocraze.com OR site:electronicscomp.com OR site:robokits.co.in)'
    q2 = f"{base} buy india price GST"
    return [
        ("google", q1),
        ("google", q2),
        ("amazon_search", base),
        ("flipkart_search", base),
    ]


class ResearchOrchestrator:
    """Runs bounded Scrapingdog discovery, extraction, matching, and telemetry."""

    def __init__(self, client: Optional[ScrapingdogClient] = None) -> None:
        self.client = client or ScrapingdogClient()

    @staticmethod
    def _is_google_wrapper_url(url: Any) -> bool:
        if not isinstance(url, str) or not url.strip():
            return False
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        is_google_host = (
            host in {"google.com", "www.google.com", "google.co.in", "www.google.co.in", "shopping.google.com", "shopping.google.co.in"}
            or host.endswith(".google.com")
            or host.endswith(".google.co.in")
        )
        return is_google_host and (parsed.path.startswith(("/url", "/goto", "/aclk")) or "google_goto" in url)

    async def _resolve_search_candidate_url(
        self, raw_link: Any, goto_link: Any = None
    ) -> Optional[str]:
        """Resolve Google /goto or /url wrappers cleanly; never leak raw redirect pages to /scrape."""
        link = str(raw_link).strip() if isinstance(raw_link, str) and raw_link.strip() else None
        goto_str = str(goto_link).strip() if isinstance(goto_link, str) and goto_link.strip() else None
        if goto_str or (link and self._is_google_wrapper_url(link)):
            target_for_goto = goto_str or link
            if target_for_goto:
                resolved_url, _ = await self.client.google_goto(target_for_goto)
                if resolved_url and not self._is_google_wrapper_url(resolved_url):
                    return resolved_url
            if link:
                qs = parse_qs(urlparse(link).query)
                for key in ("url", "q", "adurl"):
                    for candidate in qs.get(key, []):
                        if candidate.startswith(("http://", "https://")) and not self._is_google_wrapper_url(candidate):
                            return candidate
            return None
        return link

    async def research_requirements(
        self,
        requirements: List[RequirementSpec],
        constraints: ProjectConstraints,
        emit: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        max_urls_per_item: int = 4,
        depth: Literal["standard", "deep_market_scan"] = "standard",
    ) -> Tuple[
        Dict[str, List[NormalizedOffer]],
        Dict[str, ProductMatchResult],
        ScrapingdogTelemetrySummary,
    ]:
        t0 = time.perf_counter()
        is_deep = depth == "deep_market_scan"
        effective_max_urls = max(max_urls_per_item, 6) if is_deep else max_urls_per_item

        def _emit(event_type: str, payload: Dict[str, Any]) -> None:
            if emit:
                emit(event_type, payload)

        acct = await self.client.get_account_info()
        _emit(
            "account_quota",
            {
                "credits_remaining": acct.get("credits_remaining"),
                "concurrency_limit": acct.get("concurrency_limit"),
                "depth": depth,
                "note": acct.get("note"),
            },
        )

        offers_by_req: Dict[str, List[NormalizedOffer]] = {}
        matches_by_offer: Dict[str, ProductMatchResult] = {}
        counters = {"discovered": 0, "duplicates": 0, "rejected": 0, "completed_reqs": 0}
        total_reqs = len(requirements)
        _emit(
            "item_progress",
            {
                "completed": 0,
                "total": total_reqs,
                "item_name": requirements[0].item_name if requirements else "",
                "elapsed_ms": 0,
                "credits_consumed": self.client.credits_consumed,
                "requests_made": len(self.client.usage_logs),
                "offers_extracted": 0,
                "rejected": 0,
            },
        )
        req_sem = asyncio.Semaphore(max(2, min(4, self.client.settings.scrapingdog_max_concurrency)))

        async def _process_req(req: RequirementSpec) -> None:
            async with req_sem:
                req_id = req.id or str(uuid.uuid4())
                req.id = req_id
                offers_by_req[req_id] = []
                seen_urls: set[str] = set()
                seen_supplier_skus: set[Tuple[str, str]] = set()
                candidate_urls: List[str] = []

                queries = build_discovery_queries(req)
                base_query = " ".join(
                    (req.mpn or f"{req.brand or ''} {req.model_number or ''} {req.item_name}".strip()).split()
                )

                for kind, q_str in queries:
                    try:
                        if kind == "google":
                            _emit("search_started", {"item": req.item_name, "endpoint": "/google", "query": q_str})
                            res, ev = await self.client.google_search(q_str, country="in", domain="google.co.in")
                            if not ev.success:
                                _emit("api_error", {"endpoint": "/google", "query": q_str, "error": ev.error_message})
                                continue
                            if res:
                                organic = res.get("organic_results") or res.get("organic_data") or []
                                for row in organic:
                                    link = await self._resolve_search_candidate_url(
                                        row.get("link") or row.get("url"),
                                        row.get("google_goto_link"),
                                    )
                                    if link and link not in seen_urls:
                                        try:
                                            safe_link = validate_public_url(link, resolve_dns=False)
                                            seen_urls.add(safe_link)
                                            candidate_urls.append(safe_link)
                                        except SecurityValidationError:
                                            continue

                        elif kind == "flipkart_search":
                            if constraints.excluded_supplier_domains and "flipkart.com" in constraints.excluded_supplier_domains:
                                continue
                            _emit("search_started", {"item": req.item_name, "endpoint": "/flipkart/search", "query": q_str})
                            fres, fev = await self.client.flipkart_search(q_str)
                            if not fev.success:
                                _emit("api_error", {"endpoint": "/flipkart/search", "query": q_str, "error": fev.error_message})
                                continue
                            if isinstance(fres, dict):
                                f_items = fres.get("search_results") or fres.get("results") or []
                                f_limit = 2 if is_deep else 1
                                for f_item in f_items[:f_limit]:
                                    if not isinstance(f_item, dict):
                                        continue
                                    f_url = f_item.get("url") or f_item.get("link")
                                    if not f_url:
                                        continue
                                    try:
                                        safe_f_url = validate_public_url(str(f_url), resolve_dns=False)
                                    except SecurityValidationError:
                                        continue
                                    f_prod_res, f_pev = await self.client.flipkart_product(safe_f_url)
                                    f_payload = f_prod_res if (f_pev.success and isinstance(f_prod_res, dict)) else f_item
                                    off = parse_flipkart_product_to_offer(
                                        f_payload,
                                        safe_f_url,
                                        req_id,
                                        fallback_title=str(f_item.get("title") or ""),
                                    )
                                    if off and off.unit_pack_price_paise is not None:
                                        dedup_key = (off.supplier_domain, off.supplier_sku or off.raw_title[:40].lower())
                                        if dedup_key in seen_supplier_skus:
                                            counters["duplicates"] += 1
                                            continue
                                        seen_supplier_skus.add(dedup_key)
                                        off = normalise_offer_pricing(off)
                                        m = evaluate_product_match(req, off)
                                        offers_by_req[req_id].append(off)
                                        matches_by_offer[off.id] = m
                                        counters["discovered"] += 1
                                        if m.match_status == MatchStatus.INCOMPATIBLE:
                                            counters["rejected"] += 1
                                            _emit("offer_rejected", {"item": req.item_name, "supplier": off.supplier_domain, "reason": m.decision_reason})
                                        else:
                                            _emit("offer_extracted", {"item": req.item_name, "supplier": off.supplier_domain, "price_paise": off.unit_pack_price_paise, "status": m.match_status.value})

                        elif kind == "amazon_search":
                            _emit("search_started", {"item": req.item_name, "endpoint": "/amazon/search", "query": q_str})
                            ares, ev = await self.client.amazon_search(q_str, domain="in", page=1)
                            if not ev.success:
                                _emit("api_error", {"endpoint": "/amazon/search", "query": q_str, "error": ev.error_message})
                                continue
                            if ares:
                                results = ares.get("results") or ares.get("organic_results") or []
                                asin_limit = 3 if is_deep else 1
                                for item in results[:asin_limit]:
                                    asin = item.get("asin")
                                    if not asin:
                                        continue
                                    prod_res, pev = await self.client.amazon_product(asin, domain="in")
                                    prod_title = ""
                                    if pev.success and prod_res:
                                        off = parse_amazon_product_to_offer(prod_res, asin, req_id)
                                        if off:
                                            prod_title = off.raw_title
                                            off = normalise_offer_pricing(off)
                                            m = evaluate_product_match(req, off)
                                            offers_by_req[req_id].append(off)
                                            matches_by_offer[off.id] = m
                                            counters["discovered"] += 1
                                            if m.match_status == MatchStatus.INCOMPATIBLE:
                                                counters["rejected"] += 1
                                                _emit("offer_rejected", {"item": req.item_name, "supplier": off.supplier_domain, "reason": m.decision_reason})
                                            else:
                                                _emit("offer_extracted", {"item": req.item_name, "supplier": off.supplier_domain, "price_paise": off.unit_pack_price_paise, "status": m.match_status.value})
                                    # Fetch competing sellers & B2B offers via /amazon/offers
                                    if is_deep or not prod_title:
                                        o_res, o_ev = await self.client.amazon_offers(asin, domain="in")
                                        if o_ev.success and isinstance(o_res, dict):
                                            for alt_off in parse_amazon_offers_to_offers(o_res, asin, req_id, prod_title):
                                                alt_off = normalise_offer_pricing(alt_off)
                                                alt_m = evaluate_product_match(req, alt_off)
                                                offers_by_req[req_id].append(alt_off)
                                                matches_by_offer[alt_off.id] = alt_m
                                                counters["discovered"] += 1
                                                if alt_m.match_status == MatchStatus.INCOMPATIBLE:
                                                    counters["rejected"] += 1
                                                else:
                                                    _emit("offer_extracted", {"item": req.item_name, "supplier": alt_off.supplier_name, "price_paise": alt_off.unit_pack_price_paise, "status": alt_m.match_status.value})
                    except ScrapingdogCreditBudgetExceeded as exc:
                        _emit("api_error", {"endpoint": kind, "error": str(exc)})
                        break

                # Conditional /google_shopping discovery when candidate URLs are scarce or in deep_market_scan
                if is_deep or len(candidate_urls) < 2:
                    try:
                        _emit("search_started", {"item": req.item_name, "endpoint": "/google_shopping", "query": base_query})
                        s_res, s_ev = await self.client.google_shopping(base_query, country="in", domain="google.co.in")
                        if s_ev.success and isinstance(s_res, dict):
                            shopping_items = s_res.get("shopping_results") or s_res.get("results") or []
                            immersive_token: Optional[str] = None
                            immersive_title = req.item_name
                            for row in shopping_items[:5]:
                                if not immersive_token:
                                    tok = row.get("immersive_product_page_token") or row.get("page_token")
                                    if isinstance(tok, str) and tok.strip():
                                        immersive_token = tok.strip()
                                        immersive_title = str(row.get("title") or req.item_name)
                                link = await self._resolve_search_candidate_url(
                                    row.get("link") or row.get("product_link"),
                                    row.get("google_goto_link"),
                                )
                                if link and link not in seen_urls:
                                    try:
                                        safe_link = validate_public_url(link, resolve_dns=False)
                                        seen_urls.add(safe_link)
                                        candidate_urls.append(safe_link)
                                    except SecurityValidationError:
                                        continue
                            if is_deep and immersive_token:
                                _emit("search_started", {"item": req.item_name, "endpoint": "/google_immersive_product", "query": immersive_title})
                                imm_res, imm_ev = await self.client.google_immersive_product(
                                    immersive_token, country="in", language="en", stores=True
                                )
                                if imm_ev.success and isinstance(imm_res, dict):
                                    for imm_off in parse_immersive_product_to_offers(imm_res, req_id, immersive_title):
                                        if constraints.excluded_supplier_domains and imm_off.supplier_domain in constraints.excluded_supplier_domains:
                                            continue
                                        dedup_key = (imm_off.supplier_domain, imm_off.raw_title[:40].lower())
                                        if dedup_key in seen_supplier_skus:
                                            counters["duplicates"] += 1
                                            continue
                                        seen_supplier_skus.add(dedup_key)
                                        imm_off = normalise_offer_pricing(imm_off)
                                        imm_m = evaluate_product_match(req, imm_off)
                                        offers_by_req[req_id].append(imm_off)
                                        matches_by_offer[imm_off.id] = imm_m
                                        counters["discovered"] += 1
                                        if imm_m.match_status == MatchStatus.INCOMPATIBLE:
                                            counters["rejected"] += 1
                                            _emit("offer_rejected", {"item": req.item_name, "supplier": imm_off.supplier_domain, "reason": imm_m.decision_reason})
                                        else:
                                            _emit("offer_extracted", {"item": req.item_name, "supplier": imm_off.supplier_name, "price_paise": imm_off.unit_pack_price_paise, "status": imm_m.match_status.value})
                        elif not s_ev.success:
                            _emit("api_error", {"endpoint": "/google_shopping", "query": base_query, "error": s_ev.error_message})
                    except ScrapingdogCreditBudgetExceeded as exc:
                        _emit("api_error", {"endpoint": "/google_shopping", "error": str(exc)})

                # Prioritise known Indian electronics domains first
                candidate_urls.sort(
                    key=lambda u: 0 if canonical_domain(u) in PRIORITY_INDIAN_DOMAINS else 1
                )
                for url in candidate_urls[:effective_max_urls]:
                    dom = canonical_domain(url)
                    if constraints.excluded_supplier_domains and dom in constraints.excluded_supplier_domains:
                        continue
                    _emit("source_discovered", {"item": req.item_name, "domain": dom, "url": url})
                    try:
                        off: Optional[NormalizedOffer] = None
                        ev = None

                        # Fast-path 1-credit Shopify product JSON feed when applicable
                        s_json = shopify_json_url(url)
                        if s_json:
                            raw_json, j_ev = await self.client.scrape_url(s_json, dynamic=False, markdown=False)
                            ev = j_ev
                            if raw_json:
                                try:
                                    payload = json.loads(raw_json)
                                    off = parse_shopify_json_to_offer(payload, url, req_id)
                                except Exception:
                                    off = None

                        if not off or off.unit_pack_price_paise is None:
                            # Tiered static-first scrape (1 credit); escalate to dynamic=true (5 credits) if needed
                            html, ev = await self.client.scrape_url(url, dynamic=False, markdown=False)
                            off = parse_product_html_to_offer(html, url, req_id) if html else None

                            if (not off or off.unit_pack_price_paise is None) and html is not None:
                                html_dyn, ev_dyn = await self.client.scrape_url(url, dynamic=True, markdown=False)
                                ev = ev_dyn
                                if html_dyn:
                                    off_dyn = parse_product_html_to_offer(html_dyn, url, req_id)
                                    if off_dyn and off_dyn.unit_pack_price_paise is not None:
                                        off = off_dyn

                            if (not off or off.unit_pack_price_paise is None) and is_deep and dom in DISTRIBUTOR_PREMIUM_DOMAINS:
                                html_prem, ev_prem = await self.client.scrape_url(url, dynamic=False, premium=True)
                                ev = ev_prem
                                if html_prem:
                                    off_prem = parse_product_html_to_offer(html_prem, url, req_id)
                                    if off_prem:
                                        off = off_prem

                        if not off:
                            _emit("api_error", {"endpoint": "/scrape", "url": url, "error": (ev.error_message if ev else None) or "No structured offer or blocked by access control"})
                            continue

                        dedup_key = (off.supplier_domain, off.supplier_sku or off.raw_title[:40].lower())
                        if dedup_key in seen_supplier_skus:
                            counters["duplicates"] += 1
                            continue
                        seen_supplier_skus.add(dedup_key)

                        off = normalise_offer_pricing(off)
                        match = evaluate_product_match(req, off)
                        offers_by_req[req_id].append(off)
                        matches_by_offer[off.id] = match
                        counters["discovered"] += 1

                        if match.match_status == MatchStatus.INCOMPATIBLE:
                            counters["rejected"] += 1
                            _emit(
                                "offer_rejected",
                                {
                                    "item": req.item_name,
                                    "supplier": off.supplier_domain,
                                    "title": off.raw_title,
                                    "reason": match.decision_reason,
                                },
                            )
                        else:
                            _emit(
                                "offer_extracted",
                                {
                                    "item": req.item_name,
                                    "supplier": off.supplier_domain,
                                    "price_paise": off.unit_pack_price_paise,
                                    "status": match.match_status.value,
                                },
                            )
                    except ScrapingdogCreditBudgetExceeded as exc:
                        _emit("api_error", {"endpoint": "/scrape", "url": url, "error": str(exc)})
                        break

                    _emit(
                        "credit_update",
                        {
                            "credits_consumed": self.client.credits_consumed,
                            "credit_budget": self.client.credit_budget,
                            "cache_hits": self.client.cache_hits,
                        },
                    )
                counters["completed_reqs"] += 1
                _emit(
                    "item_progress",
                    {
                        "completed": counters["completed_reqs"],
                        "total": total_reqs,
                        "item_name": req.item_name,
                        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                        "credits_consumed": self.client.credits_consumed,
                        "requests_made": len(self.client.usage_logs),
                        "offers_extracted": sum(len(v) for v in offers_by_req.values()),
                        "rejected": counters["rejected"],
                    },
                )

        await asyncio.gather(*[_process_req(req) for req in requirements])

        # Pack 2: Live shipping & GST policy corroboration for matched domains (deep_market_scan)
        if is_deep:
            matched_domains = {
                off.supplier_domain
                for lst in offers_by_req.values()
                for off in lst
                if matches_by_offer.get(off.id) and matches_by_offer[off.id].match_status != MatchStatus.INCOMPATIBLE
            }
            for dom in sorted(matched_domains):
                profile = get_supplier_profile(dom)
                if not profile.shipping_policy_url:
                    continue
                try:
                    safe_policy = validate_public_url(profile.shipping_policy_url, resolve_dns=False)
                    policy_html, p_ev = await self.client.scrape_url(safe_policy, dynamic=False, markdown=False)
                    if p_ev.success and policy_html:
                        extra_ev = corroborate_supplier_policy_html(policy_html, safe_policy, dom)
                        if extra_ev:
                            for lst in offers_by_req.values():
                                for off in lst:
                                    if off.supplier_domain == dom:
                                        existing_fields = {ev.field_name for ev in off.evidence}
                                        for item_ev in extra_ev:
                                            if item_ev.field_name != "gst" or "gst" not in existing_fields:
                                                off.evidence.append(item_ev)
                            _emit("policy_corroborated", {"domain": dom, "fields": [e.field_name for e in extra_ev]})
                except (SecurityValidationError, ScrapingdogCreditBudgetExceeded):
                    continue

        duration_ms = int((time.perf_counter() - t0) * 1000)
        telemetry = build_telemetry_summary(
            client=self.client,
            account_info=acct,
            offers_by_req=offers_by_req,
            discovered_sources=counters["discovered"],
            duplicates_removed=counters["duplicates"],
            incompatible_rejected=counters["rejected"],
            research_duration_ms=duration_ms,
            optimisation_duration_ms=0,
        )
        return offers_by_req, matches_by_offer, telemetry


def build_telemetry_summary(
    client: ScrapingdogClient,
    account_info: Dict[str, Any],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    discovered_sources: int,
    duplicates_removed: int,
    incompatible_rejected: int,
    research_duration_ms: int,
    optimisation_duration_ms: int,
) -> ScrapingdogTelemetrySummary:
    logs = client.usage_logs
    by_ep: Dict[str, int] = {}
    ok = 0
    fail = 0
    for lg in logs:
        by_ep[lg.endpoint] = by_ep.get(lg.endpoint, 0) + 1
        if lg.success:
            ok += 1
        else:
            fail += 1

    all_offers = [o for lst in offers_by_req.values() for o in lst]
    total_ev_fields = 0
    confirmed_ev_fields = 0
    for o in all_offers:
        for ev in o.evidence:
            total_ev_fields += 1
            if ev.verification_status.value in {"confirmed", "corroborated"}:
                confirmed_ev_fields += 1
    coverage = round((confirmed_ev_fields / total_ev_fields) * 100.0, 1) if total_ev_fields else 0.0

    return ScrapingdogTelemetrySummary(
        account_credits_remaining=account_info.get("credits_remaining"),
        account_concurrency_limit=account_info.get("concurrency_limit"),
        account_status_note=account_info.get("note", ""),
        requests_made=len(logs),
        successful_requests=ok,
        failed_requests=fail,
        cache_hits=client.cache_hits,
        credits_consumed=client.credits_consumed,
        credit_accounting_note="Estimated from published endpoint and geotargeting rates, not a provider invoice. Account-specific charges can differ; live balance is read from /account.",
        by_endpoint=by_ep,
        sources_discovered=discovered_sources,
        offers_extracted=len(all_offers),
        duplicates_removed=duplicates_removed,
        incompatible_rejected=incompatible_rejected,
        evidence_coverage_pct=coverage,
        research_duration_ms=research_duration_ms,
        optimisation_duration_ms=optimisation_duration_ms,
        logs=[
            {
                "endpoint": l.endpoint,
                "target": redact_provider_secrets(l.query_or_url),
                "http_status": l.http_status,
                "success": l.success,
                "cache_hit": l.cache_hit,
                "credits_charged": l.credits_charged,
                "latency_ms": l.latency_ms,
                "error": redact_provider_secrets(l.error_message),
            }
            for l in logs
        ],
    )
