from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field


@dataclass
class Listing:
    id: str
    address: str
    suburb: str
    postcode: str = ""
    property_type: str = ""
    price_display: str = ""
    price_min: int | None = None
    price_max: int | None = None
    bedrooms: int | None = None
    bathrooms: int | None = None
    carspaces: int | None = None
    land_area_m2: float | None = None
    lat: float | None = None
    lon: float | None = None
    headline: str = ""
    description: str = ""
    url: str = ""
    source: str = ""


@dataclass
class Criteria:
    budget_max: int
    suburbs: list[str] = field(default_factory=list)  # empty = anywhere the source returns
    state: str = "SA"
    property_types: list[str] = field(default_factory=lambda: ["House", "Townhouse"])
    min_bedrooms: int = 0
    min_bathrooms: int = 0
    min_carspaces: int = 0
    min_land_m2: float | None = None
    anchor_name: str = ""  # e.g. "Adelaide CBD" or your workplace
    anchor_lat: float | None = None
    anchor_lon: float | None = None
    max_distance_km: float | None = None
    must_have: list[str] = field(default_factory=list)  # fuzzy, judged by the LLM from the listing text
    nice_to_have: list[str] = field(default_factory=list)
    stretch_pct: float = 5.0  # allow "stretch" listings up to this % over budget
    weights: dict[str, float] = field(default_factory=lambda: {"price": 3.0, "space": 1.5, "distance": 2.0, "nice": 2.0})

    def __post_init__(self) -> None:
        # A criteria file may set only some weights; keep defaults for the rest.
        defaults = {"price": 3.0, "space": 1.5, "distance": 2.0, "nice": 2.0}
        self.weights = {**defaults, **(self.weights or {})}

    def fingerprint(self) -> str:
        """Changes when anything the LLM judge depends on changes (used as a cache key)."""
        return hashlib.sha256(json.dumps([self.must_have, self.nice_to_have], sort_keys=True).encode()).hexdigest()[:12]


@dataclass
class Judgement:
    features: dict[str, str]  # feature -> "yes" | "no" | "unknown"
    evidence: dict[str, str]
    red_flags: list[str]
    summary: str

    def to_json(self) -> str:
        return json.dumps(asdict(self))


@dataclass
class Scored:
    listing: Listing
    budget_fit: str  # within | stretch | over | unknown
    distance_km: float | None
    judgement: Judgement | None
    score: float
    reasons: list[str]
    excluded: str = ""  # non-empty = why it was dropped
