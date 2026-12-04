"""CSV source: listings you collected yourself (copy/paste, exports, a spreadsheet).

The always-legal fallback. Columns (header row required, extra columns ignored):
id,address,suburb,postcode,property_type,price_display,bedrooms,bathrooms,carspaces,land_area_m2,lat,lon,headline,description,url
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..models import Criteria, Listing
from ..price import parse_price


def _int(v: str) -> int | None:
    try:
        return int(float(v)) if v.strip() else None
    except ValueError:
        return None


def _float(v: str) -> float | None:
    try:
        return float(v) if v.strip() else None
    except ValueError:
        return None


class CSVSource:
    name = "csv"

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def fetch(self, criteria: Criteria) -> list[Listing]:
        out = []
        with self.path.open(newline="", encoding="utf-8-sig") as f:  # utf-8-sig: tolerate Excel's BOM
            for row in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                lo, hi = parse_price(row.get("price_display"))
                out.append(
                    Listing(
                        id=row.get("id") or row.get("url") or row.get("address", ""),
                        address=row.get("address", ""),
                        suburb=row.get("suburb", "").title(),
                        postcode=row.get("postcode", ""),
                        property_type=row.get("property_type", ""),
                        price_display=row.get("price_display", ""),
                        price_min=lo,
                        price_max=hi,
                        bedrooms=_int(row.get("bedrooms", "")),
                        bathrooms=_int(row.get("bathrooms", "")),
                        carspaces=_int(row.get("carspaces", "")),
                        land_area_m2=_float(row.get("land_area_m2", "")),
                        lat=_float(row.get("lat", "")),
                        lon=_float(row.get("lon", "")),
                        headline=row.get("headline", ""),
                        description=row.get("description", ""),
                        url=row.get("url", ""),
                        source="csv",
                    )
                )
        return out
