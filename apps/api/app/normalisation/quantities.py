"""Exact quantity bases. A price buys a pack, never an implicit gram/metre."""
import re
from fractions import Fraction

from app.schemas import NormalizedOffer, RequirementSpec

UNITS = {
    **{u: ("mass", Fraction(1), "g") for u in ("g", "gm", "gms", "gram", "grams")},
    **{u: ("mass", Fraction(1000), "kg") for u in ("kg", "kgs", "kilogram", "kilograms")},
    **{u: ("length", Fraction(1), "m") for u in ("m", "meter", "meters", "metre", "metres", "mtr", "mtrs")},
    **{u: ("length", Fraction(1, 100), "cm") for u in ("cm", "centimeter", "centimeters", "centimetre", "centimetres")},
    **{u: ("length", Fraction(1, 1000), "mm") for u in ("mm", "millimeter", "millimeters", "millimetre", "millimetres")},
    **{u: ("length", Fraction(381, 1250), "ft") for u in ("ft", "feet", "foot")},
}
MEASURE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(kilograms?|kgs?|grams?|gms?|gm|g|metres?|meters?|mtrs?|mtr|m|centimetres?|centimeters?|cm|feet|foot|ft)\b", re.IGNORECASE)
COUNT = re.compile(r"\b(?:pack\s*of|set\s*of|combo\s*of|qty\s*:?)\s*(\d+)\b|\b(\d+)\s*(?:pcs|pieces|nos|units)\b", re.IGNORECASE)


def physical_unit(unit: str) -> bool:
    return unit.strip().lower() in UNITS


def quantity_snapshot_current(requirements, payload):
    return payload.get("quantity_normalisation_version", 0) >= 1 or not any(physical_unit(r.get("unit", "pcs")) for r in requirements)


def measured_content(text: str):
    """Read an explicit sold mass/length, excluding AWG and technical diameter."""
    matches = list(MEASURE.finditer(text))
    # mm usually describes diameter. Accept it only with an explicit length label.
    matches += list(re.finditer(r"\blength\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(mm)\b", text, re.IGNORECASE))
    values = {(UNITS[m[2].lower()][0], Fraction(m[1]) * UNITS[m[2].lower()][1]) for m in matches}
    return values


def normalise_offer_quantity(req: RequirementSpec, offer: NormalizedOffer) -> NormalizedOffer:
    if not physical_unit(req.unit):
        return offer.model_copy(update={"pack_size": offer.source_pack_size, "quantity_unit": None, "quantity_error": None}) if offer.source_pack_size is not None else offer
    dimension, factor, unit = UNITS[req.unit.strip().lower()]
    # The title is product-specific source text. Never infer sold lengths from URL slugs.
    values = measured_content(offer.raw_title)
    specs = offer.extracted_specs
    if not values and specs.get("sold_quantity") is not None and specs.get("sold_unit"):
        source_unit = UNITS.get(str(specs["sold_unit"]).lower())
        if source_unit:
            try:
                values = {(source_unit[0], Fraction(str(specs["sold_quantity"])) * source_unit[1])}
            except (ValueError, ZeroDivisionError):
                pass
    error = None
    pack = None
    count_match = COUNT.search(offer.raw_title)
    count = int(count_match[1] or count_match[2]) if count_match else 1
    if len(values) != 1:
        error = f"Confirm sold {req.unit} per pack from the product listing."
    else:
        found_dimension, amount = next(iter(values))
        if count > 1 and not re.search(r"\beach\b", offer.raw_title, re.IGNORECASE):
            error = "Confirm whether the stated mass/length is per piece or for the whole multipack."
        elif found_dimension != dimension:
            error = f"Sold measure cannot fulfil a requirement in {req.unit}."
        else:
            pack = amount * count / factor
            if pack <= 0 or pack.denominator != 1 or pack > 1000000:
                error = f"Confirm pack quantity using a smaller whole-number requirement unit than {req.unit}."
    return offer.model_copy(update={
        "quantity_unit": unit,
        "quantity_error": error,
        "source_pack_size": count,
        "pack_size": int(pack) if pack is not None and error is None else 1,
    })


def prepare_quantity_inputs(requirements, offers_by_req, matches_by_offer):
    """Re-evaluate retained physical-unit snapshots without changing source prices."""
    from app.matching.equivalence import evaluate_product_match
    offers = dict(offers_by_req)
    matches = dict(matches_by_offer)
    for req in requirements:
        if not physical_unit(req.unit):
            continue
        candidates = []
        for raw in offers.get(req.id or "", []):
            offer = normalise_offer_quantity(req, raw)
            old = matches.get(offer.id)
            match = evaluate_product_match(req, offer, bool(old and old.user_override_approved))
            if old:
                match.user_dismissed = old.user_dismissed
            matches[offer.id] = match
            candidates.append(offer)
        offers[req.id or ""] = candidates
    return offers, matches
