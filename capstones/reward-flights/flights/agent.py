"""The conversational front end: an agent with reward-search tools.

The agent decides WHAT to search (dates to widen, alternative airports,
cabins) and explains results; the tools do the searching deterministically.
It cannot book anything: there is deliberately no booking tool. Irreversible,
money-like actions stay with the human (chapter 13).
"""

from __future__ import annotations

import json
import tomllib
from datetime import date
from pathlib import Path

from harness import Agent, AgentConfig, ToolRegistry, tool
from harness.providers.base import Provider

from .models import CABINS, SearchRequest
from .rank import cheapest_per_day, rank, summarize
from .sources.base import AwardSource
from .store import Store


def make_tools(source: AwardSource, store: Store, watchlist_path: Path, cache_ttl_s: float = 3 * 3600) -> list:
    @tool(parallel_safe=True, max_output_chars=6000)
    def search_awards(
        origin: str,
        destination: str,
        start_date: str,
        end_date: str,
        cabin: str = "business",
        max_points: int | None = None,
        direct_only: bool = False,
        travellers: int = 1,
    ) -> str:
        """Search reward seats bookable with Qantas Points (cached availability, one-way).
        Use comma-separated IATA codes to search several airports at once (e.g. "HND,NRT").

        Args:
            origin: IATA code(s) to fly from, e.g. "ADL" or "ADL,MEL".
            destination: IATA code(s) to fly to.
            start_date: First departure date, YYYY-MM-DD.
            end_date: Last departure date, YYYY-MM-DD (max ~1 year range).
            cabin: economy, premium, business or first.
            max_points: Only show options at or under this many points per person.
            direct_only: Only non-stop flights.
            travellers: Number of seats needed.
        """
        if cabin not in CABINS:
            raise ValueError(f"cabin must be one of {CABINS}")
        req = SearchRequest(
            origins=[c.strip().upper() for c in origin.split(",")],
            destinations=[c.strip().upper() for c in destination.split(",")],
            start_date=start_date,
            end_date=end_date,
            cabins=[cabin],
            max_points=max_points,
            direct_only=direct_only,
            min_seats=travellers,
        )
        problems = req.validate()
        if problems:
            raise ValueError("; ".join(problems))
        key = req.cache_key()
        options = store.get_cached(key, cache_ttl_s)
        if options is None:
            options = source.search(req)
            store.put_cache(key, options)
        best = cheapest_per_day(options)
        return summarize(rank(best))

    @tool(parallel_safe=True)
    def list_watchlist() -> str:
        """Show the saved searches that the scheduled scan checks for new availability."""
        if not watchlist_path.exists():
            return "No watchlist yet."
        return watchlist_path.read_text(encoding="utf-8")

    @tool(requires_approval=True)
    def add_to_watchlist(name: str, origin: str, destination: str, start_date: str, end_date: str, cabin: str = "business", max_points: int | None = None) -> str:
        """Add a search to the watchlist so the scheduled scan alerts on NEW availability. Asks the user first.

        Args:
            name: Short label, e.g. "Tokyo May business".
            origin: Comma-separated IATA codes.
            destination: Comma-separated IATA codes.
            start_date: YYYY-MM-DD.
            end_date: YYYY-MM-DD.
            cabin: economy, premium, business or first.
            max_points: Optional points ceiling.
        """
        codes = lambda s: [c.strip().upper() for c in s.split(",") if c.strip()]  # noqa: E731
        req = SearchRequest(codes(origin), codes(destination), start_date, end_date, [cabin], max_points)
        if problems := req.validate():
            raise ValueError("; ".join(problems))
        # json.dumps produces valid TOML strings/arrays and escapes quotes in names like "Isaac's trip".
        block = (
            f"\n[[watch]]\nname = {json.dumps(name)}\norigins = {json.dumps(req.origins)}\n"
            f"destinations = {json.dumps(req.destinations)}\nstart_date = {json.dumps(start_date)}\n"
            f"end_date = {json.dumps(end_date)}\ncabins = {json.dumps([cabin])}\n"
            + (f"max_points = {int(max_points)}\n" if max_points else "")
        )
        with watchlist_path.open("a", encoding="utf-8") as f:
            f.write(block)
        tomllib.loads(watchlist_path.read_text(encoding="utf-8"))  # fail loudly if we wrote bad TOML
        return f"Added '{name}' to {watchlist_path.name}."

    return [search_awards, list_watchlist, add_to_watchlist]


def system_prompt(home: str) -> str:
    return f"""You help a traveller in Adelaide find flights they can book with Qantas Points.
Today is {date.today().isoformat()}. Home airport: {home}. Search one-way legs; for a return trip, search each direction.
- Search wide first (whole month, all airports of a city), then narrow down.
- Results are CACHED availability that may be stale: always tell the user to confirm on qantas.com before transferring or using points.
- Points prices exclude taxes and carrier charges, which can be significant on some partner airlines.
- You cannot book. Never ask for login details, card numbers or passport details.
Answer with a short recommendation, then the best 3-5 options."""


def build_agent(provider: Provider, source: AwardSource, store: Store, watchlist: Path, *, home: str = "ADL", **kw) -> Agent:
    tools = ToolRegistry().add(*make_tools(source, store, watchlist))
    return Agent(provider, tools, AgentConfig(system=system_prompt(home), max_turns=15, max_cost_usd=0.50), **kw)
