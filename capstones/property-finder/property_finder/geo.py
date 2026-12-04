"""Distances. Straight-line by default; optional real driving time via OpenRouteService.

Straight-line ("as the crow flies") distance is free and instant but
underestimates travel: a river or rail line can double a commute. For real
commute times use a routing API. OpenRouteService has a free tier with an API
key (openrouteservice.org); Google's Routes API is paid after its free credit.
Public transport times need GTFS data (Adelaide Metro publishes a GTFS feed)
and a router such as OpenTripPlanner, a good stretch goal.
"""

from __future__ import annotations

import math
import os

import httpx


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def driving_minutes(lat1: float, lon1: float, lat2: float, lon2: float, *, client: httpx.Client | None = None) -> float | None:
    """Driving time via OpenRouteService (needs ORS_API_KEY). Returns None if unavailable."""
    key = os.environ.get("ORS_API_KEY")
    if not key:
        return None
    http = client or httpx.Client(timeout=20)
    r = http.get(
        "https://api.openrouteservice.org/v2/directions/driving-car",
        params={"api_key": key, "start": f"{lon1},{lat1}", "end": f"{lon2},{lat2}"},  # NOTE: lon,lat order!
    )
    if r.status_code != 200:
        return None
    return r.json()["features"][0]["properties"]["summary"]["duration"] / 60
