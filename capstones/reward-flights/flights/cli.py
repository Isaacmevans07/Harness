"""Command line for the reward-flight finder.

  # deterministic search (no LLM)
  uv run python -m flights search ADL HND,NRT 2027-05-01 2027-05-31 --cabin business --fixture data/sample_seats_aero.json

  # scheduled scan of a watchlist: alerts only on NEW availability (cron / launchd / Task Scheduler)
  uv run python -m flights scan watchlist.toml

  # plain-English assistant
  uv run python -m flights ask "Business to Tokyo in May 2027, under 150k" --model claude-cli:sonnet

Add --fixture data/sample_seats_aero.json to any command to work offline with sample data.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from harness import console_approver, get_provider
from harness.cli import load_dotenv, printer

from .models import SearchRequest
from .notify import notify
from .parse import parse_request
from .rank import rank, summarize
from .sources import FixtureSource, SeatsAeroSource
from .store import Store


def make_source(args, store: Store):
    if args.fixture:
        return FixtureSource(args.fixture)
    return SeatsAeroSource(on_call=store.record_call)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    common = argparse.ArgumentParser(add_help=False)  # options shared by every sub-command
    common.add_argument("--fixture", help="use a seats.aero-shaped JSON file instead of the API")
    common.add_argument("--db", default="flights.sqlite")
    ap = argparse.ArgumentParser(prog="flights")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", parents=[common])
    s.add_argument("origins")
    s.add_argument("destinations")
    s.add_argument("start_date")
    s.add_argument("end_date")
    s.add_argument("--cabin", default="business")
    s.add_argument("--max-points", type=int)
    s.add_argument("--direct", action="store_true")
    s.add_argument("--seats", type=int, default=1)

    sc = sub.add_parser("scan", parents=[common])
    sc.add_argument("watchlist")

    a = sub.add_parser("ask", parents=[common])
    a.add_argument("question")
    a.add_argument("--model", default="claude-cli:sonnet")
    a.add_argument("--home", default="ADL")

    p = sub.add_parser("parse", parents=[common], help="show how a question is turned into a structured search")
    p.add_argument("question")
    p.add_argument("--model", default="claude-cli:haiku")

    args = ap.parse_args(argv)
    store = Store(args.db)

    if args.cmd == "search":
        req = SearchRequest(args.origins.upper().split(","), args.destinations.upper().split(","), args.start_date,
                            args.end_date, [args.cabin], args.max_points, direct_only=args.direct, min_seats=args.seats)
        if problems := req.validate():
            print("Invalid search:", "; ".join(problems))
            return 2
        print(summarize(rank(make_source(args, store).search(req))))
    elif args.cmd == "scan":
        source = make_source(args, store)
        config = tomllib.loads(Path(args.watchlist).read_text(encoding="utf-8"))
        for w in config.get("watch", []):
            name = w.pop("name", "watch")
            req = SearchRequest(**w)
            if problems := req.validate():
                print(f"[{name}] skipped: {problems}")
                continue
            fresh = store.new_options(rank(source.search(req)))
            print(f"[{name}] {len(fresh)} new option(s)")
            notify(fresh, title=f"Reward seats: {name}")
        print(f"(seats.aero calls today: {store.calls_today()})")
    elif args.cmd == "parse":
        print(parse_request(args.question, get_provider(args.model)))
    elif args.cmd == "ask":
        from .agent import build_agent

        agent = build_agent(get_provider(args.model), make_source(args, store), store, Path("watchlist.toml"),
                            home=args.home, approver=console_approver, on_event=printer)
        print("\n" + agent.run(args.question).text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
