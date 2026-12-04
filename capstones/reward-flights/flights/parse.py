"""Plain English -> a validated SearchRequest, using an LLM as a PARSER.

"Business to Tokyo sometime in May for two, under 150k" becomes:
    SearchRequest(origins=["ADL"], destinations=["HND","NRT"], start_date="2027-05-01",
                  end_date="2027-05-31", cabins=["business"], max_points=150000, min_seats=2)

Techniques on show:
  * STRUCTURED OUTPUT VIA A TOOL: we give the model exactly one tool whose
    input schema IS our data structure, and tell it to call it. The tool is
    never "run"; we just read its arguments. Works on every provider with
    native tool calling, and via prompted tool calling on `claude -p`.
  * TODAY'S DATE IN THE PROMPT: models don't know the date. Without it,
    "next May" is resolved against their training cutoff. Classic bug.
  * VALIDATE, THEN RETRY ONCE WITH THE ERRORS: never trust LLM output;
    feeding validation errors back usually fixes it.
"""

from __future__ import annotations

from dataclasses import fields
from datetime import date

from harness.messages import Message, text, tool_result
from harness.providers.base import Provider

from .models import CABINS, SearchRequest

SCHEMA = {
    "type": "object",
    "properties": {
        "origins": {"type": "array", "items": {"type": "string"}, "description": "IATA airport codes, e.g. ['ADL']"},
        "destinations": {"type": "array", "items": {"type": "string"}, "description": "IATA codes; include all main airports of a city (Tokyo: HND, NRT)"},
        "start_date": {"type": "string", "description": "YYYY-MM-DD"},
        "end_date": {"type": "string", "description": "YYYY-MM-DD"},
        "cabins": {"type": "array", "items": {"type": "string", "enum": list(CABINS)}},
        "max_points": {"type": ["integer", "null"], "description": "Max points per person one-way, or null"},
        "direct_only": {"type": "boolean"},
        "min_seats": {"type": "integer", "minimum": 1, "description": "Number of travellers"},
    },
    "required": ["origins", "destinations", "start_date", "end_date", "cabins"],
}

TOOL = {"name": "submit_search", "description": "Submit the structured reward-flight search.", "input_schema": SCHEMA}


def system_prompt(home_airport: str, today: date) -> str:
    return f"""You convert a traveller's request into a reward-flight search by calling submit_search exactly once.
Today's date is {today.isoformat()}. Resolve relative dates ("May", "next month", "Christmas") to the NEXT future occurrence.
If no origin is given, the traveller flies from {home_airport}. If no cabin is given, use ["business"].
If no dates are given, search the next 90 days. One-way searches only; for a return trip, the outbound leg.
Use 3-letter IATA codes and include every major airport of a city (London: LHR, LGW; Tokyo: HND, NRT)."""


def parse_request(question: str, provider: Provider, *, home_airport: str = "ADL", today: date | None = None) -> SearchRequest:
    today = today or date.today()
    messages: list[Message] = [{"role": "user", "content": [text(question)]}]
    for attempt in range(2):
        resp = provider.complete(system=system_prompt(home_airport, today), messages=messages, tools=[TOOL], max_tokens=800)
        call = next((b for b in resp.content if b["type"] == "tool_use" and b["name"] == "submit_search"), None)
        if call is None:
            raise ValueError("The model did not call submit_search. Try a larger model or rephrase.")
        args = {k: v for k, v in call["input"].items() if k in {f.name for f in fields(SearchRequest)}}
        args["origins"] = [c.strip().upper() for c in args.get("origins", [])]
        args["destinations"] = [c.strip().upper() for c in args.get("destinations", [])]
        if args.get("max_points") in ("", 0):
            args["max_points"] = None
        try:
            req = SearchRequest(**args)
            problems = req.validate()
        except TypeError as e:
            req, problems = None, [str(e)]
        if not problems and req is not None:
            return req
        if attempt == 0:  # one repair round: show the model what was wrong
            messages.append({"role": "assistant", "content": resp.content})
            messages.append({"role": "user", "content": [tool_result(call["id"], "Invalid: " + "; ".join(problems), True)]})
    raise ValueError(f"Could not build a valid search: {problems}")
