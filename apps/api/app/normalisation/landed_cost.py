"""Deterministic Offer Normalisation and Landed Cost Engine.

All financial arithmetic uses Python's Decimal with ROUND_HALF_UP and integer paise
(1 INR = 100 paise) so floating-point precision drift never occurs.
"""

from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from urllib.parse import urlparse

from app.schemas import EvidenceStatus, NormalizedOffer, PriceTier


HUNDRED = Decimal("100")
BPS_DIVISOR = Decimal("10000")


def inr_to_paise(amount: Decimal | str | int | float) -> int:
    """Convert an INR amount to integer paise deterministically."""
    d = Decimal(str(amount))
    return int((d * HUNDRED).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def paise_to_inr_str(paise: int) -> str:
    """Format integer paise as an INR string with 2 decimals."""
    d = (Decimal(paise) / HUNDRED).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"₹{d:,.2f}"


def compute_tax_split_paise(
    displayed_price_paise: int,
    tax_inclusive: Optional[bool],
    gst_rate_bps: Optional[int],
) -> Tuple[int, Optional[int]]:
    """Return (gross_cash_outlay_paise, estimated_ex_gst_net_paise).

    Rules:
    - Never silently assume GST is 0% or ITC is claimable.
    - If tax_inclusive is True: gross = displayed, net = displayed / (1 + gst_rate).
    - If tax_inclusive is False and gst_rate_bps is known: gross = displayed * (1 + gst_rate), net = displayed.
    - If tax_inclusive is None (unknown): gross = displayed (with unknown GST warning), net = None.
    """
    price = Decimal(displayed_price_paise)
    if tax_inclusive is None:
        return displayed_price_paise, None

    if gst_rate_bps is None or gst_rate_bps < 0:
        return displayed_price_paise, None

    rate = Decimal(gst_rate_bps) / BPS_DIVISOR
    if tax_inclusive:
        gross = displayed_price_paise
        net = int((price / (Decimal("1") + rate)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return gross, net
    else:
        gross = int((price * (Decimal("1") + rate)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        net = displayed_price_paise
        return gross, net


def normalise_offer_pricing(offer: NormalizedOffer) -> NormalizedOffer:
    """Derive money without overwriting source tier prices (idempotent).

    Older exclusive-tax snapshots overwrote tier source values. They cannot be
    reconstructed reliably, so require fresh research rather than guessing tax.
    """
    if offer.unit_pack_price_paise is None:
        return offer
    if (offer.price_tiers and offer.tax_inclusive is False
            and offer.gross_unit_pack_price_paise is not None
            and offer.pricing_normalisation_version < 2):
        return offer.model_copy(update={"pricing_requires_refresh": True})

    gross, net = compute_tax_split_paise(
        offer.unit_pack_price_paise,
        offer.tax_inclusive,
        offer.gst_rate_bps,
    )

    norm_tiers = []
    for tier in offer.price_tiers:
        t_gross, t_net = compute_tax_split_paise(
            tier.unit_pack_price_paise,
            offer.tax_inclusive,
            offer.gst_rate_bps,
        )
        norm_tiers.append(
            PriceTier(
                min_packs=tier.min_packs,
                max_packs=tier.max_packs,
                unit_pack_price_paise=tier.unit_pack_price_paise,
                gross_unit_pack_price_paise=t_gross,
                net_unit_pack_price_paise=t_net,
            )
        )

    return offer.model_copy(
        update={
            "gross_unit_pack_price_paise": gross,
            "net_unit_pack_price_paise": net,
            "price_tiers": norm_tiers,
            "pricing_normalisation_version": 2,
        }
    )


def effective_pack_price_paise(
    offer: NormalizedOffer, packs: int, claim_itc: bool = False
) -> Optional[int]:
    """Return effective price per pack in paise for a given pack count.

    Uses gross cash outlay by default; uses net-of-ITC only when claim_itc=True
    AND GST invoice eligibility & ex-GST net price are verified.
    """
    if offer.unit_pack_price_paise is None:
        return None
    if offer.pricing_requires_refresh:
        return None

    base_gross = compute_tax_split_paise(offer.unit_pack_price_paise, offer.tax_inclusive, offer.gst_rate_bps)[0]

    # Source tier prices remain unchanged; derive gross once for this evaluation.
    chosen_gross = base_gross
    if offer.price_tiers and packs > 0:
        applicable = [
            t
            for t in offer.price_tiers
            if packs >= t.min_packs and (t.max_packs is None or packs <= t.max_packs)
        ]
        if applicable:
            chosen_gross = min(compute_tax_split_paise(t.unit_pack_price_paise, offer.tax_inclusive, offer.gst_rate_bps)[0] for t in applicable)

    if claim_itc and offer.gst_invoice_supported is True and offer.tax_inclusive is not None:
        _, net = compute_tax_split_paise(
            chosen_gross, True, offer.gst_rate_bps
        )
        if net is not None:
            return net

    return chosen_gross


CRITICAL_EVIDENCE_FIELDS = ("price", "stock", "specifications", "shipping", "gst")


def has_verified_field_evidence(offer: NormalizedOffer, field_name: str, now: Optional[datetime] = None) -> bool:
    """Require a fresh, usable source observation; demo data is never live proof.

    Price, availability and delivery expire after six hours. Less volatile
    policy/specification observations expire after thirty days. The newest
    observation governs, so older positive evidence cannot hide a new conflict.
    """
    def utc(value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    records = [ev for ev in offer.evidence if ev.field_name == field_name]
    if not records:
        return False
    latest = max(utc(ev.retrieved_at) for ev in records)
    records = [ev for ev in records if utc(ev.retrieved_at) == latest]
    current = utc(now or datetime.now(timezone.utc))
    age = current - latest
    ttl = timedelta(hours=6) if field_name in {"price", "stock", "delivery_estimate"} else timedelta(days=30)
    if age < -timedelta(minutes=5) or age > ttl:
        return False
    return all(
        ev.verification_status in {EvidenceStatus.CONFIRMED, EvidenceStatus.CORROBORATED}
        and ev.extraction_method != "demo_snapshot"
        and bool(ev.extracted_value and ev.extracted_value.strip())
        and urlparse(ev.source_url).scheme in {"http", "https"}
        and bool(urlparse(ev.source_url).hostname)
        for ev in records
    )


def critical_evidence_coverage(offer: NormalizedOffer) -> Tuple[int, int, list[str]]:
    present = {
        "price": offer.unit_pack_price_paise is not None and not offer.pricing_requires_refresh,
        "stock": offer.stock_status.value in {"in_stock", "low_stock"},
        "specifications": bool(offer.extracted_specs or offer.extracted_mpn or offer.raw_title.strip()),
        "shipping": offer.base_shipping_paise is not None,
        "gst": offer.tax_inclusive is not None and (offer.tax_inclusive or offer.gst_rate_bps is not None),
    }
    warnings = []
    confirmed = 0
    for name in CRITICAL_EVIDENCE_FIELDS:
        if present[name] and has_verified_field_evidence(offer, name):
            confirmed += 1
        else:
            warnings.append(f"{name.capitalize()}: missing, stale or unconfirmed evidence")
    if offer.pricing_requires_refresh:
        warnings.append("Legacy tax-tier pricing requires fresh research")
    return confirmed, len(CRITICAL_EVIDENCE_FIELDS), warnings


def has_verified_critical_evidence(offer: NormalizedOffer) -> Tuple[bool, list[str]]:
    confirmed, required, warnings = critical_evidence_coverage(offer)
    return confirmed == required, warnings
