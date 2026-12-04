"""Offline source: reads seats.aero-shaped JSON from disk.

Lets you build and test everything (ranking, alerts, the agent) without an
API key or network, and without spending your daily call budget. The sample
file in data/ is MADE-UP data in the real response shape.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..models import AwardOption, SearchRequest
from .base import filter_options
from .seats_aero import parse_availability


class FixtureSource:
    name = "fixture"

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def search(self, req: SearchRequest) -> list[AwardOption]:
        body = json.loads(self.path.read_text(encoding="utf-8"))
        rows = body.get("data", body) if isinstance(body, dict) else body
        options = [o for row in rows for o in parse_availability(row)]
        return filter_options(options, req)
