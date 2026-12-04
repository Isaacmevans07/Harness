"""Hard filters and an explainable score.

Every point in the score comes with a human-readable reason. If you can't
explain why listing A beat listing B, you can't trust the ranking, and you
can't debug it when it's wrong.
"""

from __future__ import annotations

from .geo import haversine_km
from .models import Criteria, Judgement, Listing, Scored
from .price import budget_fit


def hard_filter(listing: Listing, c: Criteria) -> tuple[str, str, float | None]:
    """Returns (excluded_reason or "", budget_fit, distance_km)."""
    fit = budget_fit(listing.price_min, listing.price_max, c.budget_max, c.stretch_pct)
    if fit == "over":
        return f"over budget ({listing.price_display})", fit, None
    if c.suburbs and listing.suburb.lower() not in {s.lower() for s in c.suburbs}:
        return f"suburb {listing.suburb} not in list", fit, None
    if c.property_types and listing.property_type and listing.property_type not in c.property_types:
        return f"type {listing.property_type}", fit, None
    for field, minimum, label in (("bedrooms", c.min_bedrooms, "bed"), ("bathrooms", c.min_bathrooms, "bath"), ("carspaces", c.min_carspaces, "car")):
        v = getattr(listing, field)
        if minimum and v is not None and v < minimum:
            return f"{v} {label} < {minimum}", fit, None
    if c.min_land_m2 and listing.land_area_m2 is not None and listing.land_area_m2 < c.min_land_m2:
        return f"land {listing.land_area_m2:.0f} m2 < {c.min_land_m2:.0f}", fit, None
    dist = None
    if c.anchor_lat is not None and c.anchor_lon is not None and listing.lat is not None and listing.lon is not None:
        dist = haversine_km(c.anchor_lat, c.anchor_lon, listing.lat, listing.lon)
        if c.max_distance_km is not None and dist > c.max_distance_km:
            return f"{dist:.1f} km from {c.anchor_name or 'anchor'}", fit, dist
    return "", fit, dist


def score(listing: Listing, c: Criteria, fit: str, dist: float | None, j: Judgement | None) -> Scored:
    w = c.weights
    s, reasons = 0.0, []
    if j:
        for f in c.must_have:
            v = j.features.get(f, "unknown")
            if v == "no":
                return Scored(listing, fit, dist, j, -1, [f"fails must-have: {f}"], excluded=f"must-have '{f}' = no")
            if v == "unknown":
                s -= 1.0
                reasons.append(f"must-have unclear: {f} (-1)")
            else:
                reasons.append(f"must-have met: {f}")
        nice_hits = [f for f in c.nice_to_have if j.features.get(f) == "yes"]
        if c.nice_to_have:
            s += w["nice"] * len(nice_hits) / len(c.nice_to_have)
            if nice_hits:
                reasons.append(f"nice-to-have: {', '.join(nice_hits)} (+{w['nice'] * len(nice_hits) / len(c.nice_to_have):.1f})")
        if j.red_flags:
            s -= 0.5 * len(j.red_flags)
            reasons.append(f"red flags: {'; '.join(j.red_flags)} (-{0.5 * len(j.red_flags):.1f})")
    if listing.price_min is not None:
        headroom = (c.budget_max - listing.price_min) / c.budget_max  # 0.1 = 10% under budget
        pts = w["price"] * max(-0.5, min(headroom * 5, 1.0))
        s += pts
        reasons.append(f"price headroom {headroom:+.0%} ({pts:+.1f})")
    else:
        reasons.append("price not disclosed (0)")
    if fit == "stretch":
        s -= 0.5
        reasons.append("stretch over budget (-0.5)")
    if listing.bedrooms and c.min_bedrooms:
        extra = min(listing.bedrooms - c.min_bedrooms, 2)
        if extra > 0:
            s += w["space"] * extra / 2
            reasons.append(f"+{extra} bedroom(s) over minimum (+{w['space'] * extra / 2:.1f})")
    if dist is not None and c.max_distance_km:
        pts = w["distance"] * (1 - dist / c.max_distance_km)
        s += pts
        reasons.append(f"{dist:.1f} km from {c.anchor_name or 'anchor'} ({pts:+.1f})")
    return Scored(listing, fit, dist, j, round(s, 2), reasons)
