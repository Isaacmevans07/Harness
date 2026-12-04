"""Parse Australian listing price text into numbers. Deterministic, heavily tested.

Real price strings are messy:
  "$650,000"                      -> (650000, 650000)
  "$650,000 - $700,000"           -> (650000, 700000)
  "$650k-$700k"                   -> (650000, 700000)
  "Offers over $600,000" / "$600,000+" / "From $600k"   -> (600000, None)
  "Under $700k" / "Offers below $700,000"               -> (None, 700000)
  "$1.2m" / "$1.25 million"       -> 1,200,000 / 1,250,000
  "Auction", "Contact Agent", "EOI", "Best offers by ..." -> (None, None)

Gotchas handled:
  * numbers that are NOT prices ("Auction Sat 14 Dec 11am", "Open 2:30pm", "3 bed")
    are ignored: we only accept numbers that start with "$" or end in k/m.
  * "$1.2m" must not be read as $1.20.
  * Weekly rents ("$550 per week") are flagged as rent, not a sale price.
This is exactly the kind of job you should NOT give an LLM: it's precise,
repetitive, and easy to test.
"""

from __future__ import annotations

import re

_NUM = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m|mil|million)?\b|\b(\d[\d,]*(?:\.\d+)?)\s*(k|m|million)\b", re.I)
_LOWER = re.compile(r"\b(over|above|from|offers over|starting|plus)\b|\+", re.I)
_UPPER = re.compile(r"\b(under|below|up to|less than|max)\b", re.I)
_RENT = re.compile(r"\b(per week|pw|p/w|/week|weekly)\b", re.I)


def _value(num: str, unit: str | None) -> int:
    v = float(num.replace(",", ""))
    unit = (unit or "").lower()
    if unit == "k":
        v *= 1_000
    elif unit in ("m", "mil", "million"):
        v *= 1_000_000
    return int(round(v))


def parse_price(text: str | None) -> tuple[int | None, int | None]:
    if not text:
        return None, None
    if _RENT.search(text):
        return None, None
    values = []
    for m in _NUM.finditer(text):
        num, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        v = _value(num, unit)
        if v >= 10_000:  # anything smaller isn't a property price (e.g. "$500 deposit")
            values.append(v)
    if not values:
        return None, None
    if len(values) >= 2:
        lo, hi = min(values[:2]), max(values[:2])
        return lo, hi
    v = values[0]
    if _UPPER.search(text):
        return None, v
    if _LOWER.search(text):
        return v, None
    return v, v


def budget_fit(lo: int | None, hi: int | None, budget: int, stretch_pct: float = 5.0) -> str:
    """within | stretch | over | unknown, using the LOW end when we have one (the optimistic read)."""
    stretch = budget * (1 + stretch_pct / 100)
    if lo is None and hi is None:
        return "unknown"
    if lo is not None:
        if lo <= budget and (hi is None or hi <= stretch):
            return "within"
        if lo <= stretch:
            return "stretch"
        return "over"
    # only an upper bound ("under $700k"): could be anywhere below it
    return "within" if hi is not None and hi <= stretch else "unknown"
