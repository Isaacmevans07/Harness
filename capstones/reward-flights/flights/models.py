from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date

CABINS = ("economy", "premium", "business", "first")
CABIN_CODES = {"economy": "Y", "premium": "W", "business": "J", "first": "F"}
IATA = re.compile(r"^[A-Z]{3}$")


@dataclass
class SearchRequest:
    origins: list[str]
    destinations: list[str]
    start_date: str  # YYYY-MM-DD
    end_date: str
    cabins: list[str] = field(default_factory=lambda: ["business"])
    max_points: int | None = None
    # Qantas Points can only be redeemed through Qantas Frequent Flyer, so the
    # default program is "qantas" (it includes partner airlines bookable with
    # Qantas Points). Add others ONLY if you hold those programs' points.
    programs: list[str] = field(default_factory=lambda: ["qantas"])
    direct_only: bool = False
    min_seats: int = 1

    def validate(self) -> list[str]:
        """Return a list of problems (empty = valid). Never trust LLM output blindly."""
        problems = []
        for code in self.origins + self.destinations:
            if not IATA.match(code):
                problems.append(f"{code!r} is not a 3-letter IATA airport code")
        if not self.origins or not self.destinations:
            problems.append("need at least one origin and one destination")
        try:
            s, e = date.fromisoformat(self.start_date), date.fromisoformat(self.end_date)
            if e < s:
                problems.append("end_date is before start_date")
            if (e - s).days > 366:
                problems.append("date range longer than a year")
        except ValueError:
            problems.append("dates must be YYYY-MM-DD")
        bad = [c for c in self.cabins if c not in CABINS]
        if bad:
            problems.append(f"unknown cabin(s) {bad}; use {list(CABINS)}")
        if self.max_points is not None and self.max_points <= 0:
            problems.append("max_points must be positive")
        if self.min_seats < 1:
            problems.append("min_seats must be >= 1")
        return problems

    def cache_key(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class AwardOption:
    date: str
    origin: str
    destination: str
    program: str
    cabin: str
    points: int
    seats: int | None
    airlines: tuple[str, ...]
    direct: bool
    updated_at: str = ""
    source_id: str = ""

    @property
    def key(self) -> str:
        """Identity for alert de-duplication: same flight/cabin/price = same alert."""
        return f"{self.program}|{self.origin}|{self.destination}|{self.date}|{self.cabin}|{self.points}"

    def line(self) -> str:
        seats = f"{self.seats} seat(s)" if self.seats else "seats ?"
        stops = "direct" if self.direct else "connecting"
        return (
            f"{self.date}  {self.origin}->{self.destination}  {self.cabin:<8} {self.points:>7,} pts  "
            f"{seats:<11} {stops:<10} {'/'.join(self.airlines) or '?'}  [{self.program}]"
        )
