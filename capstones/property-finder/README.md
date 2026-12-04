# Capstone B: Adelaide property finder

Course chapter 15 explains the design; this file is the quick reference.

## What it does
Collects listings for your suburbs, parses messy price text, applies hard filters (budget, bedrooms, distance), asks a cheap LLM to judge fuzzy must-haves from each listing's text (with evidence quotes), scores everything with explainable reasons, and writes a Markdown shortlist.

## Data sources
- **Domain developer API** (`--source domain`): official API with a free tier on sign-up. Put `DOMAIN_CLIENT_ID` and `DOMAIN_CLIENT_SECRET` in `../../.env`. Check the field names and quota in the developer portal.
- **CSV** (`--source csv:path.csv`): listings you collect yourself. `data/sample_listings.csv` is **fictional** (made-up addresses in real suburbs) for practice.
- realestate.com.au has no public API and its terms prohibit scraping; this project doesn't scrape it.

## Run it
```bash
cd capstones/property-finder
uv sync --extra dev
uv run pytest -q
cp criteria.example.toml criteria.toml          # edit budget, suburbs, must-haves
uv run python -m property_finder criteria.toml --source csv:data/sample_listings.csv --no-judge
uv run python -m property_finder criteria.toml --source csv:data/sample_listings.csv --judge claude-cli:haiku
uv run python -m property_finder criteria.toml --source csv:data/sample_listings.csv --judge ollama:qwen3.5:9b --workers 1
```
Run it once with `--no-judge` and once with a judge, then compare: without the judge, the "renovator's delight" ranks first because it's cheapest.

Not financial advice. It's a shortlisting aid: inspect, get a building inspection, and talk to a conveyancer and lender.

## Extension ideas
1. Real commute times: OpenRouteService for driving, or Adelaide Metro GTFS + OpenTripPlanner for public transport.
2. School zones: SA government publishes zone boundaries on data.sa.gov.au. Point-in-polygon test with `shapely`.
3. Photo judging: send listing photos to a vision model for "north-facing yard", "dated kitchen".
4. Suburb context: SA government quarterly median house prices (data.sa.gov.au) to flag listings priced well above or below the suburb median.
5. Daily run + alerts for new listings that score above a threshold (reuse the store/notify pattern from Capstone A).
