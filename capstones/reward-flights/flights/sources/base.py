"""The AwardSource interface: anything that can answer "what reward seats exist?".

Coding against an interface (like a Java interface) means the rest of the app
doesn't care where data comes from: the seats.aero API today, a fixture file
in tests, something else later. Python's Protocol is structural typing: any
class with a matching `search` method qualifies, no inheritance needed.
"""

from __future__ import annotations

from typing import Protocol

from ..models import AwardOption, SearchRequest


class AwardSource(Protocol):
    name: str

    def search(self, req: SearchRequest) -> list[AwardOption]: ...


def filter_options(options: list[AwardOption], req: SearchRequest) -> list[AwardOption]:
    """Apply the request's constraints locally (sources may be looser than we want)."""
    out = []
    for o in options:
        if o.origin not in req.origins or o.destination not in req.destinations:
            continue
        if not (req.start_date <= o.date <= req.end_date):  # ISO dates compare correctly as strings
            continue
        if o.cabin not in req.cabins or o.program not in req.programs:
            continue
        if req.max_points is not None and o.points > req.max_points:
            continue
        if req.direct_only and not o.direct:
            continue
        if o.seats is not None and o.seats < req.min_seats:
            continue
        out.append(o)
    return out
