"""Supplier Metadata Registry & Hybrid HTML/JSON-LD Offer Extractors.

Combines known Indian electronics supplier shipping/GST policy rules
(sourced from public pages) with generic schema.org JSON-LD + DOM + Markdown
extraction for dynamically discovered suppliers.
"""

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.matching.equivalence import extract_attributes_from_text
from app.normalisation.landed_cost import inr_to_paise
from app.schemas import (
    EvidenceStatus,
    FieldEvidence,
    NormalizedOffer,
    PriceTier,
    StockStatus,
    SupplierProfile,
)
from app.security.guards import sanitize_scraped_html


# Publicly documented supplier baseline policies (verified in pre-implementation research;
# treated as policy_page metadata and overridden whenever a product page exposes specifics)
KNOWN_SUPPLIERS: Dict[str, SupplierProfile] = {
    "robu.in": SupplierProfile(
        domain="robu.in",
        display_name="Robu.in (Macfos Ltd)",
        supplier_type="authorised_distributor",
        gst_invoice_supported=True,
        base_shipping_paise=4900,  # ₹49 standard shipping
        free_shipping_threshold_paise=99900,  # periodic ₹999 threshold
        mov_paise=0,
        shipping_policy_url="https://robu.in/shipping-policy/",
        contact_url="https://robu.in/contact-us/",
    ),
    "robocraze.com": SupplierProfile(
        domain="robocraze.com",
        display_name="Robocraze",
        supplier_type="independent",
        gst_invoice_supported=True,
        base_shipping_paise=6000,
        free_shipping_threshold_paise=99900,
        mov_paise=0,
        shipping_policy_url="https://robocraze.com/pages/shipping-policy",
        contact_url="https://robocraze.com/pages/contact-us",
    ),
    "electronicscomp.com": SupplierProfile(
        domain="electronicscomp.com",
        display_name="ElectronicsComp",
        supplier_type="independent",
        gst_invoice_supported=True,
        base_shipping_paise=5500,
        free_shipping_threshold_paise=150000,
        mov_paise=0,
        shipping_policy_url="https://www.electronicscomp.com/shipping-policy",
        contact_url="https://www.electronicscomp.com/index.php?route=information/contact",
    ),
    "robokits.co.in": SupplierProfile(
        domain="robokits.co.in",
        display_name="Robokits India",
        supplier_type="independent",
        gst_invoice_supported=True,
        base_shipping_paise=7500,
        free_shipping_threshold_paise=200000,
        mov_paise=0,
        shipping_policy_url="https://robokits.co.in/shipping-returns",
        contact_url="https://robokits.co.in/contact_us.html",
    ),
    "in.element14.com": SupplierProfile(
        domain="in.element14.com",
        display_name="element14 India",
        supplier_type="authorised_distributor",
        gst_invoice_supported=True,
        base_shipping_paise=20000,  # ₹200 under ₹7,000
        free_shipping_threshold_paise=700000,
        mov_paise=0,
        shipping_policy_url="https://in.element14.com/delivery-information",
        contact_url="https://in.element14.com/contact-us",
    ),
    "digikey.in": SupplierProfile(
        domain="digikey.in",
        display_name="DigiKey India",
        supplier_type="authorised_distributor",
        gst_invoice_supported=True,
        base_shipping_paise=120000,  # ₹1,200 under ₹7,000
        free_shipping_threshold_paise=700000,
        mov_paise=0,
        shipping_policy_url="https://www.digikey.in/en/help-support/delivery-information",
        contact_url="https://www.digikey.in/en/help-support",
    ),
    "mouser.in": SupplierProfile(
        domain="mouser.in",
        display_name="Mouser Electronics India",
        supplier_type="authorised_distributor",
        gst_invoice_supported=True,
        base_shipping_paise=120000,
        free_shipping_threshold_paise=None,
        mov_paise=0,
        shipping_policy_url="https://www.mouser.in/help/",
        contact_url="https://www.mouser.in/contact/",
    ),
    "amazon.in": SupplierProfile(
        domain="amazon.in",
        display_name="Amazon.in Business",
        supplier_type="marketplace",
        gst_invoice_supported=True,
        base_shipping_paise=4000,
        free_shipping_threshold_paise=49900,
        mov_paise=0,
        shipping_policy_url="https://www.amazon.in/gp/help/customer/display.html",
        contact_url="https://www.amazon.in/gp/help/customer/display.html",
    ),
    "flipkart.com": SupplierProfile(
        domain="flipkart.com",
        display_name="Flipkart India",
        supplier_type="marketplace",
        gst_invoice_supported=True,
        base_shipping_paise=4000,
        free_shipping_threshold_paise=50000,
        mov_paise=0,
        shipping_policy_url="https://www.flipkart.com/pages/shipping",
        contact_url="https://www.flipkart.com/helpcentre",
    ),
}


def _safe_float_rating(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    if m := re.search(r"(\d(?:\.\d+)?)", str(raw)):
        val = float(m.group(1))
        if 0.0 <= val <= 5.0:
            return round(val, 2)
    return None


def _safe_int_count(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    digits = re.sub(r"[^\d]", "", str(raw))
    return int(digits) if digits else None


def _extract_contact_rating_and_delivery(
    soup: Optional[BeautifulSoup],
    clean_text: str,
    json_ld_products: Optional[List[Dict[str, Any]]] = None,
) -> tuple[Optional[str], Optional[str], Optional[float], Optional[int], Optional[int], Optional[str]]:
    """Extract only observed public contact info, aggregateRating, and explicit dispatch/delivery days."""
    email: Optional[str] = None
    phone: Optional[str] = None
    rating: Optional[float] = None
    reviews_count: Optional[int] = None
    delivery_days: Optional[int] = None
    delivery_snippet: Optional[str] = None

    if soup is not None:
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            low = href.lower()
            if not email and low.startswith("mailto:"):
                cand = href[7:].split("?")[0].strip()
                if "@" in cand and not any(x in cand.lower() for x in ("noreply", "no-reply", "example.com", "sentry")):
                    email = cand[:120]
            elif not phone and low.startswith("tel:"):
                cand_p = re.sub(r"[^\d+\- ]", "", href[4:]).strip()
                digits = re.sub(r"\D", "", cand_p)
                if 8 <= len(digits) <= 15:
                    phone = cand_p[:30]

    if not email:
        if em_m := re.search(r"\b([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)\b", clean_text[:25000]):
            cand = em_m.group(1)
            if not any(x in cand.lower() for x in ("noreply", "no-reply", "example.com", ".png", ".jpg")):
                email = cand[:120]

    if not phone:
        if ph_m := re.search(r"(?:(?:\+?91[\s\-]?|0?)[6-9]\d{9}|1800[\s\-]?\d{3}[\s\-]?\d{3,4})\b", clean_text[:25000]):
            phone = ph_m.group(0).strip()[:30]

    for prod in json_ld_products or []:
        agg = prod.get("aggregateRating")
        if isinstance(agg, dict):
            r = _safe_float_rating(agg.get("ratingValue"))
            c = _safe_int_count(agg.get("reviewCount") or agg.get("ratingCount"))
            if r is not None:
                rating = r
            if c is not None:
                reviews_count = c
            if rating is not None:
                break

    low_txt = clean_text.lower()
    if m_del := re.search(
        r"(?:estimated\s+delivery|delivery\s+(?:in|within|by)|ships\s+(?:in|within)|dispatched?\s+(?:in|within))[^.\n]{0,40}?(\d{1,2})\s*(?:(?:-|to|–)\s*(\d{1,2})\s*)?(business\s+days?|working\s+days?|days?|hours?)",
        low_txt,
    ):
        num_hi = int(m_del.group(2) or m_del.group(1))
        unit = m_del.group(3)
        if "hour" in unit:
            delivery_days = max(1, (num_hi + 23) // 24)
        elif 1 <= num_hi <= 60:
            delivery_days = num_hi
        if delivery_days is not None:
            delivery_snippet = m_del.group(0).strip()[:140]

    return email, phone, rating, reviews_count, delivery_days, delivery_snippet


def canonical_domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def get_supplier_profile(domain: str) -> SupplierProfile:
    if domain in KNOWN_SUPPLIERS:
        return KNOWN_SUPPLIERS[domain]
    return SupplierProfile(
        domain=domain,
        display_name=domain,
        supplier_type="unverified",
        gst_invoice_supported=None,
        base_shipping_paise=None,
        free_shipping_threshold_paise=None,
    )


def _extract_json_ld_products(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    products: List[Dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if "@graph" in node and isinstance(node["@graph"], list):
                nodes.extend(node["@graph"])
                continue
            node_type = str(node.get("@type", "")).lower()
            if "product" in node_type:
                products.append(node)
    return products


def _extract_woocommerce_tiers(
    soup: BeautifulSoup, pack_price_paise: Optional[int]
) -> List[PriceTier]:
    """Extract WooCommerce quantity-discount tiers (e.g. Robu.in bulk price tables)."""
    tiers: List[PriceTier] = []
    seen_mins: set[int] = set()
    rows = soup.select("table.tiered-pricing-table tr, tr[data-min], .price-tiers tr, .bulk-pricing tr")
    for row in rows:
        min_attr = row.get("data-min") or row.get("data-tiered-quantity")
        max_attr = row.get("data-max")
        price_attr = row.get("data-price")
        cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
        min_packs: Optional[int] = int(min_attr) if str(min_attr or "").isdigit() else None
        max_packs: Optional[int] = int(max_attr) if str(max_attr or "").isdigit() else None
        tier_price: Optional[int] = _parse_inr_price(price_attr) if price_attr else None

        if (min_packs is None or tier_price is None) and len(cells) >= 2:
            if m_rng := re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)", cells[0]):
                min_packs = int(m_rng.group(1))
                max_packs = int(m_rng.group(2))
            elif m_plus := re.search(r"(\d+)\s*\+?", cells[0]):
                min_packs = int(m_plus.group(1))
            for cell in cells[1:]:
                parsed = _parse_inr_price(cell)
                if parsed and parsed > 0:
                    tier_price = parsed
                    break

        if (
            min_packs
            and min_packs >= 1
            and tier_price
            and tier_price > 0
            and min_packs not in seen_mins
        ):
            if pack_price_paise and tier_price > pack_price_paise * 2:
                continue
            seen_mins.add(min_packs)
            tiers.append(
                PriceTier(
                    min_packs=min_packs,
                    max_packs=max_packs if (max_packs and max_packs >= min_packs) else None,
                    unit_pack_price_paise=tier_price,
                )
            )
    return sorted(tiers, key=lambda t: t.min_packs)


def _parse_inr_price(raw_val: Any) -> Optional[int]:
    if raw_val is None:
        return None
    s = str(raw_val).replace(",", "").strip()
    m = re.search(r"(\d+(?:\.\d{1,2})?)", s)
    if not m:
        return None
    try:
        return inr_to_paise(m.group(1))
    except Exception:
        return None


def parse_product_html_to_offer(
    html: str,
    url: str,
    requirement_id: str,
) -> Optional[NormalizedOffer]:
    """Extract a NormalizedOffer with field-level provenance from public HTML."""
    # Check for obvious anti-bot / CAPTCHA gate (never bypass)
    lower_html = html[:8000].lower()
    if any(
        marker in lower_html
        for marker in ("cf-turnstile", "g-recaptcha", "verify you are human", "attention required! | cloudflare")
    ):
        return None

    dom = canonical_domain(url)
    profile = get_supplier_profile(dom)
    soup = BeautifulSoup(html, "lxml")
    now = datetime.now(timezone.utc)
    evidence: List[FieldEvidence] = []

    title = ""
    price_paise: Optional[int] = None
    sku: Optional[str] = None
    mpn: Optional[str] = None
    stock_status = StockStatus.UNKNOWN
    tax_inclusive: Optional[bool] = None
    method = "dom_selector"

    # 1. Try JSON-LD schema.org/Product first (deterministic & reliable across WooCommerce/Shopify)
    ld_products = _extract_json_ld_products(soup)
    if ld_products:
        prod = ld_products[0]
        method = "json_ld"
        title = str(prod.get("name") or "").strip()
        sku = str(prod.get("sku") or "") or None
        mpn = str(prod.get("mpn") or "") or None

        offers_raw = prod.get("offers")
        offer_obj = offers_raw[0] if isinstance(offers_raw, list) and offers_raw else offers_raw
        if isinstance(offer_obj, dict):
            price_paise = _parse_inr_price(
                offer_obj.get("price") or offer_obj.get("lowPrice")
            )
            avail = str(offer_obj.get("availability") or "").lower()
            if "instock" in avail:
                stock_status = StockStatus.IN_STOCK
            elif "outofstock" in avail:
                stock_status = StockStatus.OUT_OF_STOCK

    # 2. Fallback to OpenGraph / standard DOM title & WooCommerce/Shopify price selectors
    if not title:
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            title = str(og_title["content"]).strip()
        elif soup.title and soup.title.string:
            title = soup.title.string.strip()

    if price_paise is None:
        for sel in (
            'meta[property="product:price:amount"]',
            'meta[property="og:price:amount"]',
            ".woocommerce-Price-amount",
            ".price ins .amount",
            ".price .amount",
            "[data-product-price]",
            ".product-price",
        ):
            el = soup.select_one(sel)
            if el:
                raw_p = el.get("content") if el.name == "meta" else el.get_text(" ", strip=True)
                parsed = _parse_inr_price(raw_p)
                if parsed and parsed > 0:
                    price_paise = parsed
                    break

    clean_text = sanitize_scraped_html(html, max_chars=40000)
    clean_lower = clean_text.lower()

    if stock_status == StockStatus.UNKNOWN:
        if "out of stock" in clean_lower or "currently unavailable" in clean_lower:
            stock_status = StockStatus.OUT_OF_STOCK
        elif "in stock" in clean_lower or "add to cart" in clean_lower:
            stock_status = StockStatus.IN_STOCK

    # Check GST inclusivity phrasing on page
    if any(p in clean_lower for p in ("incl. gst", "inclusive of all taxes", "including gst", "incl. of all taxes")):
        tax_inclusive = True
    elif any(p in clean_lower for p in ("+ gst", "excl. gst", "excluding gst", "plus gst")):
        tax_inclusive = False
    elif dom in {"robu.in", "robocraze.com", "robokits.co.in", "amazon.in"}:
        tax_inclusive = True

    if not title and price_paise is None:
        return None

    attrs = extract_attributes_from_text(f"{title} {clean_text[:1200]}")
    pack_size = int(attrs.pop("pack_size", 1))
    attrs.pop("model_tokens", None)

    if price_paise is not None:
        evidence.append(
            FieldEvidence(
                field_name="price",
                extracted_value=f"₹{price_paise / 100:.2f}",
                supporting_snippet=f"{title[:100]} — price extracted via {method}",
                source_url=url,
                source_domain=dom,
                extraction_method=method,  # type: ignore[arg-type]
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            )
        )
    else:
        evidence.append(
            FieldEvidence(
                field_name="price",
                extracted_value=None,
                supporting_snippet="No numeric price found on page.",
                source_url=url,
                source_domain=dom,
                extraction_method=method,  # type: ignore[arg-type]
                verification_status=EvidenceStatus.UNKNOWN,
                retrieved_at=now,
            )
        )

    evidence.append(
        FieldEvidence(
            field_name="stock",
            extracted_value=stock_status.value,
            supporting_snippet=f"Stock indicator: {stock_status.value} (exact unit count not published)",
            source_url=url,
            source_domain=dom,
            extraction_method=method,  # type: ignore[arg-type]
            verification_status=(
                EvidenceStatus.CONFIRMED
                if stock_status != StockStatus.UNKNOWN
                else EvidenceStatus.UNKNOWN
            ),
            retrieved_at=now,
        )
    )

    evidence.append(
        FieldEvidence(
            field_name="specifications",
            extracted_value=json.dumps(attrs) if attrs else title[:120],
            supporting_snippet=title[:180],
            source_url=url,
            source_domain=dom,
            extraction_method=method,  # type: ignore[arg-type]
            verification_status=EvidenceStatus.CONFIRMED if attrs else EvidenceStatus.ESTIMATED,
            retrieved_at=now,
        )
    )

    if profile.base_shipping_paise is not None:
        evidence.append(
            FieldEvidence(
                field_name="shipping",
                extracted_value=f"₹{profile.base_shipping_paise / 100:.2f} (free >= ₹{(profile.free_shipping_threshold_paise or 0)/100:.0f})",
                supporting_snippet=f"Published {profile.display_name} shipping policy",
                source_url=profile.shipping_policy_url or url,
                source_domain=dom,
                extraction_method="policy_page",
                verification_status=EvidenceStatus.ESTIMATED,
                retrieved_at=now,
            )
        )

    if tax_inclusive is not None:
        evidence.append(
            FieldEvidence(
                field_name="gst",
                extracted_value="inclusive" if tax_inclusive else "exclusive",
                supporting_snippet="Extracted tax display status",
                source_url=url,
                source_domain=dom,
                extraction_method=method,  # type: ignore[arg-type]
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            )
        )

    price_tiers = _extract_woocommerce_tiers(soup, price_paise)
    sup_email, sup_phone, sup_rating, sup_rev_count, explicit_deliv_days, deliv_snip = (
        _extract_contact_rating_and_delivery(soup, clean_text, ld_products)
    )
    if explicit_deliv_days is not None and deliv_snip:
        evidence.append(
            FieldEvidence(
                field_name="delivery_estimate",
                extracted_value=f"{explicit_deliv_days} days",
                supporting_snippet=deliv_snip,
                source_url=url,
                source_domain=dom,
                extraction_method=method,  # type: ignore[arg-type]
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            )
        )

    return NormalizedOffer(
        id=str(uuid.uuid4()),
        requirement_id=requirement_id,
        supplier_domain=dom,
        supplier_name=profile.display_name,
        supplier_type=profile.supplier_type,
        offer_url=url,
        supplier_sku=sku,
        raw_title=title or url,
        extracted_mpn=mpn,
        extracted_specs=attrs,
        pack_size=pack_size,
        moq_packs=1,
        unit_pack_price_paise=price_paise,
        price_tiers=price_tiers,
        tax_inclusive=tax_inclusive,
        gst_rate_bps=1800,
        available_stock_packs=None,
        stock_status=stock_status,
        estimated_delivery_days=explicit_deliv_days if explicit_deliv_days is not None else (4 if dom in KNOWN_SUPPLIERS else None),
        base_shipping_paise=profile.base_shipping_paise,
        free_shipping_threshold_paise=profile.free_shipping_threshold_paise,
        mov_paise=profile.mov_paise,
        gst_invoice_supported=profile.gst_invoice_supported,
        supplier_email=sup_email or profile.support_email,
        supplier_phone=sup_phone or profile.support_phone,
        supplier_rating=sup_rating,
        supplier_reviews_count=sup_rev_count,
        contact_url=profile.contact_url,
        policy_url=profile.shipping_policy_url,
        is_demo_cached=False,
        retrieved_at=now,
        evidence=evidence,
    )


def parse_shopify_json_to_offer(
    payload: Dict[str, Any], url: str, requirement_id: str
) -> Optional[NormalizedOffer]:
    """Convert Shopify /products/<handle>.json payload (e.g. Robocraze) into NormalizedOffer."""
    prod = payload.get("product") if isinstance(payload.get("product"), dict) else payload
    if not isinstance(prod, dict):
        return None
    title = str(prod.get("title") or "").strip()
    if not title:
        return None
    variants = prod.get("variants") if isinstance(prod.get("variants"), list) else []
    variant = variants[0] if variants and isinstance(variants[0], dict) else {}
    price_paise = _parse_inr_price(variant.get("price") or prod.get("price"))
    available = variant.get("available")
    stock = (
        StockStatus.IN_STOCK
        if available is True
        else StockStatus.OUT_OF_STOCK
        if available is False
        else StockStatus.UNKNOWN
    )
    sku = str(variant.get("sku") or prod.get("id") or "") or None
    dom = canonical_domain(url)
    profile = get_supplier_profile(dom)
    body_text = BeautifulSoup(str(prod.get("body_html") or ""), "lxml").get_text(" ", strip=True)
    attrs = extract_attributes_from_text(f"{title} {body_text[:1000]}")
    pack_size = int(attrs.pop("pack_size", 1))
    attrs.pop("model_tokens", None)
    now = datetime.now(timezone.utc)
    evidence = [
        FieldEvidence(
            field_name="price",
            extracted_value=f"₹{price_paise / 100:.2f}" if price_paise else None,
            supporting_snippet=f"Shopify JSON variant price for {title[:80]}",
            source_url=url,
            source_domain=dom,
            extraction_method="json_ld",
            verification_status=EvidenceStatus.CONFIRMED if price_paise else EvidenceStatus.UNKNOWN,
            retrieved_at=now,
        ),
        FieldEvidence(
            field_name="stock",
            extracted_value=stock.value,
            supporting_snippet=f"Shopify variant available={available}",
            source_url=url,
            source_domain=dom,
            extraction_method="json_ld",
            verification_status=EvidenceStatus.CONFIRMED if stock != StockStatus.UNKNOWN else EvidenceStatus.UNKNOWN,
            retrieved_at=now,
        ),
        FieldEvidence(
            field_name="specifications",
            extracted_value=json.dumps(attrs) if attrs else title[:120],
            supporting_snippet=title[:180],
            source_url=url,
            source_domain=dom,
            extraction_method="json_ld",
            verification_status=EvidenceStatus.CONFIRMED if attrs else EvidenceStatus.ESTIMATED,
            retrieved_at=now,
        ),
    ]
    return NormalizedOffer(
        id=str(uuid.uuid4()),
        requirement_id=requirement_id,
        supplier_domain=dom,
        supplier_name=profile.display_name,
        supplier_type=profile.supplier_type,
        offer_url=url,
        supplier_sku=sku,
        raw_title=title,
        extracted_mpn=sku,
        extracted_specs=attrs,
        pack_size=pack_size,
        moq_packs=1,
        unit_pack_price_paise=price_paise,
        tax_inclusive=True if dom in {"robu.in", "robocraze.com"} else None,
        gst_rate_bps=1800,
        stock_status=stock,
        estimated_delivery_days=4 if dom in KNOWN_SUPPLIERS else None,
        base_shipping_paise=profile.base_shipping_paise,
        free_shipping_threshold_paise=profile.free_shipping_threshold_paise,
        mov_paise=profile.mov_paise,
        gst_invoice_supported=profile.gst_invoice_supported,
        supplier_email=profile.support_email,
        supplier_phone=profile.support_phone,
        contact_url=profile.contact_url,
        policy_url=profile.shipping_policy_url,
        is_demo_cached=False,
        retrieved_at=now,
        evidence=evidence,
    )


def parse_amazon_product_to_offer(
    payload: Dict[str, Any], asin: str, requirement_id: str
) -> Optional[NormalizedOffer]:
    """Convert Scrapingdog /amazon/product JSON into NormalizedOffer."""
    title = str(payload.get("title") or "").strip()
    if not title:
        return None
    price_paise = _parse_inr_price(
        payload.get("price") or payload.get("price_string") or payload.get("mrp")
    )
    avail = str(payload.get("availability_status") or payload.get("availability") or "").lower()
    stock = StockStatus.IN_STOCK if "in stock" in avail else StockStatus.UNKNOWN
    if "unavailable" in avail or "out of stock" in avail:
        stock = StockStatus.OUT_OF_STOCK

    url = str(payload.get("url") or f"https://www.amazon.in/dp/{asin}")
    now = datetime.now(timezone.utc)
    attrs = extract_attributes_from_text(title)
    pack_size = int(attrs.pop("pack_size", 1))
    attrs.pop("model_tokens", None)
    profile = get_supplier_profile("amazon.in")

    evidence = [
        FieldEvidence(
            field_name="price",
            extracted_value=f"₹{price_paise / 100:.2f}" if price_paise else None,
            supporting_snippet=f"Amazon.in ASIN {asin}: {title[:100]}",
            source_url=url,
            source_domain="amazon.in",
            extraction_method="amazon_api",
            verification_status=EvidenceStatus.CONFIRMED if price_paise else EvidenceStatus.UNKNOWN,
            retrieved_at=now,
        ),
        FieldEvidence(
            field_name="stock",
            extracted_value=stock.value,
            supporting_snippet=avail or "Amazon availability",
            source_url=url,
            source_domain="amazon.in",
            extraction_method="amazon_api",
            verification_status=EvidenceStatus.CONFIRMED if stock != StockStatus.UNKNOWN else EvidenceStatus.UNKNOWN,
            retrieved_at=now,
        ),
    ]

    return NormalizedOffer(
        id=str(uuid.uuid4()),
        requirement_id=requirement_id,
        supplier_domain="amazon.in",
        supplier_name=profile.display_name,
        supplier_type="marketplace",
        offer_url=url,
        seller_name=str(payload.get("sold_by") or "Amazon.in Seller"),
        supplier_sku=asin,
        raw_title=title,
        extracted_specs=attrs,
        pack_size=pack_size,
        moq_packs=1,
        unit_pack_price_paise=price_paise,
        tax_inclusive=True,
        gst_rate_bps=1800,
        stock_status=stock,
        estimated_delivery_days=3,
        base_shipping_paise=profile.base_shipping_paise,
        free_shipping_threshold_paise=profile.free_shipping_threshold_paise,
        gst_invoice_supported=True,
        supplier_rating=_safe_float_rating(payload.get("average_rating") or payload.get("rating") or payload.get("stars")),
        supplier_reviews_count=_safe_int_count(payload.get("total_reviews") or payload.get("reviews_count") or payload.get("ratings_count")),
        contact_url=profile.contact_url,
        policy_url=profile.shipping_policy_url,
        is_demo_cached=False,
        retrieved_at=now,
        evidence=evidence,
    )


def shopify_json_url(url: str) -> Optional[str]:
    """Return canonical Shopify /products/<handle>.json endpoint when applicable."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = parsed.path.rstrip("/")
    if not path or "/products/" not in path:
        return None
    if path.endswith(".json") or path.endswith(".html") or parsed.query:
        return None
    if host in {"robocraze.com"} or "/products/" in path:
        return f"{parsed.scheme}://{parsed.netloc}{path}.json"
    return None


def parse_amazon_offers_to_offers(
    payload: Dict[str, Any],
    asin: str,
    requirement_id: str,
    fallback_title: str = "",
) -> List[NormalizedOffer]:
    """Convert Scrapingdog /amazon/offers competing sellers into NormalizedOffer candidates."""
    raw_offers = payload.get("offers") or payload.get("sellers") or []
    if not isinstance(raw_offers, list):
        return []
    title = str(payload.get("title") or payload.get("product_title") or fallback_title or f"Amazon.in ASIN {asin}").strip()
    url = str(payload.get("url") or f"https://www.amazon.in/dp/{asin}")
    now = datetime.now(timezone.utc)
    attrs = extract_attributes_from_text(title)
    pack_size = int(attrs.pop("pack_size", 1))
    attrs.pop("model_tokens", None)
    profile = get_supplier_profile("amazon.in")
    out: List[NormalizedOffer] = []

    for idx, entry in enumerate(raw_offers[:3]):
        if not isinstance(entry, dict):
            continue
        price_paise = _parse_inr_price(entry.get("price") or entry.get("price_string") or entry.get("listing_price"))
        if not price_paise or price_paise <= 0:
            continue
        seller = str(entry.get("seller") or entry.get("sold_by") or entry.get("seller_name") or f"Amazon.in Seller #{idx + 1}").strip()
        avail_txt = str(entry.get("availability") or entry.get("condition") or "in stock").lower()
        stock = StockStatus.OUT_OF_STOCK if "out of stock" in avail_txt or "unavailable" in avail_txt else StockStatus.IN_STOCK
        evidence = [
            FieldEvidence(
                field_name="price",
                extracted_value=f"₹{price_paise / 100:.2f}",
                supporting_snippet=f"Amazon /amazon/offers seller '{seller}' for ASIN {asin}",
                source_url=url,
                source_domain="amazon.in",
                extraction_method="amazon_api",
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            ),
            FieldEvidence(
                field_name="stock",
                extracted_value=stock.value,
                supporting_snippet=avail_txt[:120] or "Amazon seller listing",
                source_url=url,
                source_domain="amazon.in",
                extraction_method="amazon_api",
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            ),
        ]
        out.append(
            NormalizedOffer(
                id=str(uuid.uuid4()),
                requirement_id=requirement_id,
                supplier_domain="amazon.in",
                supplier_name=f"{profile.display_name} ({seller})"[:80],
                supplier_type="marketplace",
                offer_url=url,
                seller_name=seller,
                supplier_sku=f"{asin}-S{idx + 1}",
                raw_title=title,
                extracted_specs=attrs,
                pack_size=pack_size,
                moq_packs=1,
                unit_pack_price_paise=price_paise,
                tax_inclusive=True,
                gst_rate_bps=1800,
                stock_status=stock,
                estimated_delivery_days=3,
                base_shipping_paise=profile.base_shipping_paise,
                free_shipping_threshold_paise=profile.free_shipping_threshold_paise,
                gst_invoice_supported=True,
                supplier_rating=_safe_float_rating(entry.get("rating") or entry.get("seller_rating")),
                supplier_reviews_count=_safe_int_count(entry.get("reviews_count") or entry.get("ratings_count")),
                contact_url=profile.contact_url,
                policy_url=profile.shipping_policy_url,
                is_demo_cached=False,
                retrieved_at=now,
                evidence=evidence,
            )
        )
    return out


def corroborate_supplier_policy_html(
    html: str,
    policy_url: str,
    domain: str,
) -> List[FieldEvidence]:
    """Extract live shipping threshold & GST invoicing confirmation from supplier policy HTML."""
    clean = sanitize_scraped_html(html, max_chars=25_000)
    lower = clean.lower()
    now = datetime.now(timezone.utc)
    corroborated: List[FieldEvidence] = []

    thresh_match = re.search(
        r"free\s+(?:shipping|delivery)(?:\s+on\s+orders?)?(?:\s+(?:above|over|worth))?\s*(?:₹|rs\.?|inr)\s*([\d,]+)",
        lower,
    )
    if thresh_match:
        snippet_start = max(0, thresh_match.start() - 30)
        corroborated.append(
            FieldEvidence(
                field_name="shipping",
                extracted_value=f"Live policy free shipping >= ₹{thresh_match.group(1)}",
                supporting_snippet=clean[snippet_start:snippet_start + 160],
                source_url=policy_url,
                source_domain=domain,
                extraction_method="policy_page",
                verification_status=EvidenceStatus.CORROBORATED,
                retrieved_at=now,
            )
        )
    elif "shipping" in lower and ("flat" in lower or "standard" in lower or "dispatch" in lower):
        pos = lower.find("shipping")
        corroborated.append(
            FieldEvidence(
                field_name="shipping",
                extracted_value="Live shipping policy fetched",
                supporting_snippet=clean[max(0, pos - 20):pos + 150],
                source_url=policy_url,
                source_domain=domain,
                extraction_method="policy_page",
                verification_status=EvidenceStatus.CORROBORATED,
                retrieved_at=now,
            )
        )

    if any(k in lower for k in ("gst invoice", "tax invoice", "gstin", "input tax credit")):
        pos = next((lower.find(k) for k in ("gst invoice", "tax invoice", "gstin", "input tax credit") if k in lower), 0)
        corroborated.append(
            FieldEvidence(
                field_name="gst",
                extracted_value="GST tax invoice supported",
                supporting_snippet=clean[max(0, pos - 20):pos + 150],
                source_url=policy_url,
                source_domain=domain,
                extraction_method="policy_page",
                verification_status=EvidenceStatus.CORROBORATED,
                retrieved_at=now,
            )
        )

    return corroborated


def parse_flipkart_product_to_offer(
    payload: Dict[str, Any],
    url: str,
    requirement_id: str,
    fallback_title: str = "",
) -> Optional[NormalizedOffer]:
    """Convert Scrapingdog /flipkart/product or search item JSON into NormalizedOffer."""
    title = str(payload.get("title") or payload.get("product_title") or payload.get("name") or fallback_title).strip()
    if not title:
        return None
    price_paise = _parse_inr_price(
        payload.get("current_price") or payload.get("selling_price") or payload.get("price") or payload.get("mrp")
    )
    in_stock_val = payload.get("in_stock")
    avail_str = str(payload.get("availability") or payload.get("stock_status") or "").lower()
    if in_stock_val is True or ("in stock" in avail_str):
        stock = StockStatus.IN_STOCK
    elif in_stock_val is False or "out of stock" in avail_str or "sold out" in avail_str or "unavailable" in avail_str:
        stock = StockStatus.OUT_OF_STOCK
    else:
        stock = StockStatus.IN_STOCK if price_paise else StockStatus.UNKNOWN

    highlights = payload.get("highlights")
    highlights_txt = " ".join(str(x) for x in highlights[:8]) if isinstance(highlights, list) else ""
    attrs = extract_attributes_from_text(f"{title} {highlights_txt}")
    pack_size = int(attrs.pop("pack_size", 1))
    attrs.pop("model_tokens", None)

    profile = get_supplier_profile("flipkart.com")
    sku = str(payload.get("product_id") or payload.get("pid") or "") or None
    seller = str(payload.get("seller") or payload.get("seller_name") or "Flipkart Seller").strip()
    now = datetime.now(timezone.utc)
    evidence = [
        FieldEvidence(
            field_name="price",
            extracted_value=f"₹{price_paise / 100:.2f}" if price_paise else None,
            supporting_snippet=f"Flipkart listing: {title[:100]}",
            source_url=url,
            source_domain="flipkart.com",
            extraction_method="flipkart_api",
            verification_status=EvidenceStatus.CONFIRMED if price_paise else EvidenceStatus.UNKNOWN,
            retrieved_at=now,
        ),
        FieldEvidence(
            field_name="stock",
            extracted_value=stock.value,
            supporting_snippet=avail_str or f"in_stock={in_stock_val}",
            source_url=url,
            source_domain="flipkart.com",
            extraction_method="flipkart_api",
            verification_status=EvidenceStatus.CONFIRMED if stock != StockStatus.UNKNOWN else EvidenceStatus.UNKNOWN,
            retrieved_at=now,
        ),
        FieldEvidence(
            field_name="specifications",
            extracted_value=json.dumps(attrs) if attrs else title[:120],
            supporting_snippet=(f"{title} {highlights_txt}")[:180],
            source_url=url,
            source_domain="flipkart.com",
            extraction_method="flipkart_api",
            verification_status=EvidenceStatus.CONFIRMED if attrs else EvidenceStatus.ESTIMATED,
            retrieved_at=now,
        ),
    ]
    return NormalizedOffer(
        id=str(uuid.uuid4()),
        requirement_id=requirement_id,
        supplier_domain="flipkart.com",
        supplier_name=profile.display_name,
        supplier_type="marketplace",
        offer_url=url,
        seller_name=seller,
        supplier_sku=sku,
        raw_title=title,
        extracted_mpn=sku,
        extracted_specs=attrs,
        pack_size=pack_size,
        moq_packs=1,
        unit_pack_price_paise=price_paise,
        tax_inclusive=True,
        gst_rate_bps=1800,
        stock_status=stock,
        estimated_delivery_days=4,
        base_shipping_paise=profile.base_shipping_paise,
        free_shipping_threshold_paise=profile.free_shipping_threshold_paise,
        gst_invoice_supported=True,
        supplier_rating=_safe_float_rating(payload.get("average_rating") or payload.get("rating") or payload.get("stars")),
        supplier_reviews_count=_safe_int_count(payload.get("total_reviews") or payload.get("reviews_count") or payload.get("ratings_count")),
        contact_url=profile.contact_url,
        policy_url=profile.shipping_policy_url,
        is_demo_cached=False,
        retrieved_at=now,
        evidence=evidence,
    )


def parse_immersive_product_to_offers(
    payload: Dict[str, Any],
    requirement_id: str,
    fallback_title: str = "",
) -> List[NormalizedOffer]:
    """Convert Scrapingdog /google_immersive_product multi-store comparison into NormalizedOffers."""
    from app.security.guards import SecurityValidationError, validate_public_url

    prod = payload.get("product_results") if isinstance(payload.get("product_results"), dict) else payload
    if not isinstance(prod, dict):
        return []
    title = str(prod.get("title") or payload.get("title") or fallback_title).strip()
    stores = prod.get("stores") or payload.get("stores") or []
    if not isinstance(stores, list) or not title:
        return []

    attrs = extract_attributes_from_text(title)
    pack_size = int(attrs.pop("pack_size", 1))
    attrs.pop("model_tokens", None)
    now = datetime.now(timezone.utc)
    offers: List[NormalizedOffer] = []

    for idx, store in enumerate(stores[:6]):
        if not isinstance(store, dict):
            continue
        raw_link = store.get("link") or store.get("url")
        if not raw_link:
            continue
        try:
            safe_url = validate_public_url(str(raw_link), resolve_dns=False)
        except SecurityValidationError:
            continue
        price_paise = _parse_inr_price(store.get("extracted_price") or store.get("price"))
        if not price_paise or price_paise <= 0:
            continue

        dom = canonical_domain(safe_url)
        profile = get_supplier_profile(dom)
        merchant_name = str(store.get("name") or store.get("seller") or profile.display_name).strip()
        ship_raw = str(store.get("shipping") or store.get("delivery") or "").strip()
        ship_lower = ship_raw.lower()
        ship_paise: Optional[int] = profile.base_shipping_paise
        if "free" in ship_lower:
            ship_paise = 0
        elif parsed_ship := _parse_inr_price(ship_raw):
            ship_paise = parsed_ship

        evidence = [
            FieldEvidence(
                field_name="price",
                extracted_value=f"₹{price_paise / 100:.2f}",
                supporting_snippet=f"Google Immersive store '{merchant_name}': {title[:100]}",
                source_url=safe_url,
                source_domain=dom,
                extraction_method="shopping_api",
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            ),
            FieldEvidence(
                field_name="specifications",
                extracted_value=json.dumps(attrs) if attrs else title[:120],
                supporting_snippet=title[:180],
                source_url=safe_url,
                source_domain=dom,
                extraction_method="shopping_api",
                verification_status=EvidenceStatus.CONFIRMED if attrs else EvidenceStatus.ESTIMATED,
                retrieved_at=now,
            ),
        ]
        if ship_raw:
            evidence.append(
                FieldEvidence(
                    field_name="shipping",
                    extracted_value=f"₹{ship_paise / 100:.2f}" if ship_paise is not None else ship_raw[:80],
                    supporting_snippet=ship_raw[:140],
                    source_url=safe_url,
                    source_domain=dom,
                    extraction_method="shopping_api",
                    verification_status=EvidenceStatus.CORROBORATED if ship_paise is not None else EvidenceStatus.ESTIMATED,
                    retrieved_at=now,
                )
            )

        offers.append(
            NormalizedOffer(
                id=str(uuid.uuid4()),
                requirement_id=requirement_id,
                supplier_domain=dom,
                supplier_name=merchant_name or profile.display_name,
                supplier_type=profile.supplier_type,
                offer_url=safe_url,
                supplier_sku=f"IMM-{idx + 1}",
                raw_title=title,
                extracted_specs=attrs,
                pack_size=pack_size,
                moq_packs=1,
                unit_pack_price_paise=price_paise,
                tax_inclusive=True if dom in {"robu.in", "robocraze.com", "amazon.in", "flipkart.com"} else None,
                gst_rate_bps=1800,
                stock_status=StockStatus.UNKNOWN,
                estimated_delivery_days=4 if dom in KNOWN_SUPPLIERS else None,
                base_shipping_paise=ship_paise,
                free_shipping_threshold_paise=profile.free_shipping_threshold_paise,
                mov_paise=profile.mov_paise,
                gst_invoice_supported=profile.gst_invoice_supported,
                supplier_rating=_safe_float_rating(store.get("rating")),
                supplier_reviews_count=_safe_int_count(store.get("reviews") or store.get("reviews_count")),
                contact_url=profile.contact_url,
                policy_url=profile.shipping_policy_url,
                is_demo_cached=False,
                retrieved_at=now,
                evidence=evidence,
            )
        )
    return offers
