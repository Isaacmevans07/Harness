"""seats.aero partner API client (Cached Search).

WHY THIS SOURCE
"Reverse engineering something that already exists" is a great learning goal,
but the existing reward-search tools work by continuously polling airline
systems at scale, which airline terms generally don't permit individuals to
do, and automating your own Qantas Frequent Flyer login risks the account your
points live in (chapter 13). seats.aero already does the polling and sells
personal API access to Pro subscribers, so we build ON it: you learn the full
architecture without putting your points at risk.

FACTS (from developers.seats.aero, checked 2026-12-04 - re-check):
  * Pro users: personal, non-commercial use, up to 1,000 calls/day; key from your seats.aero settings.
  * Auth header: `Partner-Authorization: <key>`.
  * GET https://seats.aero/partnerapi/search with origin_airport, destination_airport (comma lists),
    start_date, end_date, sources (programs), cabins, only_direct_flights, take (10-1000), cursor, skip.
  * Response: {data: [availability...], count, hasMore, cursor}. Each availability summarises one
    route/date/program with per-cabin fields: YAvailable, YMileageCost (a STRING), YRemainingSeats,
    YAirlines, YDirect (Y/W/J/F = economy/premium/business/first).
  * Cached data can be stale ("phantom availability"): always confirm on qantas.com before you
    transfer or burn points. Taxes/carrier charges are not in /search results (use /trips/{id}).
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from ..models import CABIN_CODES, AwardOption, SearchRequest
from .base import filter_options

BASE = "https://seats.aero/partnerapi"


def _int(v: Any) -> int | None:
    try:
        return int(str(v).replace(",", "")) if v not in (None, "", 0, "0") else None
    except ValueError:
        return None


def parse_availability(row: dict[str, Any]) -> list[AwardOption]:
    """One seats.aero availability object -> one AwardOption per AVAILABLE cabin."""
    route = row.get("Route") or {}
    origin = route.get("OriginAirport") or row.get("OriginAirport", "")
    dest = route.get("DestinationAirport") or row.get("DestinationAirport", "")
    program = row.get("Source") or route.get("Source", "")
    out = []
    for cabin, code in CABIN_CODES.items():
        if not row.get(f"{code}Available"):
            continue
        points = _int(row.get(f"{code}MileageCost"))
        if points is None:
            continue  # available but no price: skip rather than guess
        airlines = tuple(a.strip() for a in str(row.get(f"{code}Airlines") or "").split(",") if a.strip())
        out.append(
            AwardOption(
                date=str(row.get("Date", ""))[:10],
                origin=origin,
                destination=dest,
                program=program,
                cabin=cabin,
                points=points,
                seats=_int(row.get(f"{code}RemainingSeats")),
                airlines=airlines,
                direct=bool(row.get(f"{code}Direct")),
                updated_at=str(row.get("UpdatedAt", "")),
                source_id=str(row.get("ID", "")),
            )
        )
    return out


class SeatsAeroSource:
    name = "seats.aero"

    def __init__(self, api_key: str | None = None, *, client: httpx.Client | None = None, on_call=None, max_pages: int = 5):
        self.api_key = api_key or os.environ.get("SEATS_AERO_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("Set SEATS_AERO_API_KEY (seats.aero Pro -> settings -> API) or use --fixture.")
        self.client = client or httpx.Client(timeout=30)
        self.on_call = on_call  # callback so the store can count calls against the daily budget
        self.max_pages = max_pages

    def search(self, req: SearchRequest) -> list[AwardOption]:
        params: dict[str, Any] = {
            "origin_airport": ",".join(req.origins),
            "destination_airport": ",".join(req.destinations),
            "start_date": req.start_date,
            "end_date": req.end_date,
            "sources": ",".join(req.programs),
            "cabins": ",".join(req.cabins),
            "only_direct_flights": str(req.direct_only).lower(),
            "take": 500,
            "order_by": "lowest_mileage",
        }
        rows: list[dict[str, Any]] = []
        for _ in range(self.max_pages):  # bounded pagination: never loop forever on a buggy cursor
            if self.on_call:
                self.on_call()
            r = self.client.get(f"{BASE}/search", params=params, headers={"Partner-Authorization": self.api_key, "accept": "application/json"})
            if r.status_code == 429:
                raise RuntimeError("seats.aero daily API limit reached; it resets at midnight UTC.")
            r.raise_for_status()
            body = r.json()
            rows.extend(body.get("data") or [])
            if not body.get("hasMore") or not body.get("cursor"):
                break
            params["cursor"] = body["cursor"]
            params["skip"] = len(rows)
        options = [o for row in rows for o in parse_availability(row)]
        return filter_options(options, req)
