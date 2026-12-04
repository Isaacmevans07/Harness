"""Deterministic ranking. No LLM needed to sort by points.

Ranking rules (edit to taste):
  1. Fewer points first (within the same cabin).
  2. Direct beats connecting at equal points.
  3. More seats beats fewer (useful when travelling with someone).
  4. Earlier date breaks ties.
"""

from __future__ import annotations

from collections import defaultdict

from .models import CABINS, AwardOption


def rank(options: list[AwardOption]) -> list[AwardOption]:
    return sorted(
        options,
        key=lambda o: (CABINS.index(o.cabin) * -1, o.points, not o.direct, -(o.seats or 0), o.date),
    )


def cheapest_per_day(options: list[AwardOption]) -> list[AwardOption]:
    """The single best option per (date, cabin): what a calendar view shows."""
    best: dict[tuple[str, str], AwardOption] = {}
    for o in options:
        k = (o.date, o.cabin)
        if k not in best or (o.points, not o.direct) < (best[k].points, not best[k].direct):
            best[k] = o
    return sorted(best.values(), key=lambda o: (o.date, CABINS.index(o.cabin)))


def summarize(options: list[AwardOption], limit: int = 15) -> str:
    if not options:
        return "No matching reward seats found."
    by_cabin: dict[str, list[AwardOption]] = defaultdict(list)
    for o in options:
        by_cabin[o.cabin].append(o)
    lines = [f"{len(options)} option(s) across {len({o.date for o in options})} date(s)."]
    for cabin in reversed(CABINS):
        if cabin in by_cabin:
            lo = min(o.points for o in by_cabin[cabin])
            lines.append(f"  {cabin}: {len(by_cabin[cabin])} option(s), from {lo:,} pts")
    lines.append("")
    lines += [o.line() for o in rank(options)[:limit]]
    lines.append("\nCached availability: confirm on qantas.com before booking. Taxes and carrier charges are extra.")
    return "\n".join(lines)
