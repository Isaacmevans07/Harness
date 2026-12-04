# Capstone A: Qantas Points reward-flight finder

Course chapter 14 explains the design; this file is the quick reference.

## What it does
- `search`: deterministic search of reward seats bookable with Qantas Points, ranked by points, directness and seats.
- `scan`: checks a watchlist on a schedule and alerts you (terminal or phone) only about **new** availability.
- `ask`: a plain-English assistant ("business to Tokyo in May under 150k for two") built on the course harness.

## Data source and rules
- Data comes from the **seats.aero partner API** (Pro subscription, personal non-commercial use, 1,000 calls/day). Put your key in `../../.env` as `SEATS_AERO_API_KEY`.
- Everything works offline with `--fixture data/sample_seats_aero.json`. That file is **made-up sample data**, not real availability.
- The tool never books, never logs in to Qantas, and never stores your Qantas Frequent Flyer credentials. Cached availability can be stale: confirm on qantas.com before transferring or using points.

## Run it
```bash
cd capstones/reward-flights
uv sync --extra dev
uv run pytest -q
uv run python -m flights search SYD,MEL,ADL HND,NRT 2027-05-01 2027-05-31 --fixture data/sample_seats_aero.json
cp watchlist.example.toml watchlist.toml
uv run python -m flights scan watchlist.toml --fixture data/sample_seats_aero.json
uv run python -m flights ask "Business to Tokyo in May 2027 under 150k" --model claude-cli:sonnet --fixture data/sample_seats_aero.json
```

## Extension ideas (in rough order of difficulty)
1. Fetch taxes and carrier charges for the top results with the `/trips/{id}` endpoint and rank by total cost.
2. Add a return-trip planner: pair outbound and inbound options within your trip-length window.
3. Cash-vs-points value: compare against a cash fare you enter and compute cents per point.
4. A small web dashboard (FastAPI + HTMX, or a Claude artifact) showing the calendar of cheapest days.
5. Turn the tools into an MCP server so Claude Code and the Claude app can use them directly.
