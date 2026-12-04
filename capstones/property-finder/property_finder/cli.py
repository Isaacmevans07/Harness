"""Run the property finder.

  uv run python -m property_finder criteria.example.toml --source csv:data/sample_listings.csv --judge claude-cli:haiku
  uv run python -m property_finder criteria.toml --source domain --judge ollama:qwen3.5:9b --workers 1 --out shortlist.md
  uv run python -m property_finder criteria.toml --source csv:data/sample_listings.csv --no-judge     # deterministic only
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from harness import get_provider
from harness.cli import load_dotenv

from .judge import JudgeCache
from .models import Criteria
from .pipeline import run
from .sources import CSVSource, DomainSource


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(prog="property_finder")
    ap.add_argument("criteria", help="TOML criteria file")
    ap.add_argument("--source", default="domain", help="domain | csv:path/to/file.csv")
    ap.add_argument("--judge", default="claude-cli:haiku", help="model spec for the per-listing judge")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--writer", help="optional model spec for an LLM-written overview")
    ap.add_argument("--workers", type=int, default=4, help="parallel judge calls (use 1 for local Ollama)")
    ap.add_argument("--out", help="write the markdown report here")
    args = ap.parse_args(argv)

    criteria = Criteria(**tomllib.loads(Path(args.criteria).read_text(encoding="utf-8")))
    source = CSVSource(args.source[4:]) if args.source.startswith("csv:") else DomainSource()
    judge = None if args.no_judge else get_provider(args.judge)
    writer = get_provider(args.writer) if args.writer else None
    report = run(criteria, source, judge, cache=JudgeCache(".judge-cache.json"), writer=writer, max_workers=args.workers)
    if args.out:
        Path(args.out).write_text(report.markdown, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(report.markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
