import json
import tomllib
from datetime import date
from pathlib import Path

import httpx
import pytest

from flights.agent import make_tools
from flights.cli import main
from flights.models import SearchRequest
from flights.parse import parse_request
from flights.rank import cheapest_per_day, rank
from flights.sources import FixtureSource, SeatsAeroSource, parse_availability
from flights.store import Store
from harness import Agent, ToolRegistry, allow_all
from harness.providers.base import ModelResponse, Usage
from harness.providers.fake import FakeProvider, call, say

DATA = Path(__file__).resolve().parents[1] / "data" / "sample_seats_aero.json"


def req(**kw):
    base = dict(origins=["SYD", "MEL", "ADL"], destinations=["HND", "NRT"], start_date="2027-05-01", end_date="2027-05-31", cabins=["business"])
    return SearchRequest(**{**base, **kw})


def test_parse_availability_one_option_per_available_cabin():
    row = {"ID": "x", "Route": {"OriginAirport": "SYD", "DestinationAirport": "HND"}, "Source": "qantas", "Date": "2027-05-03",
           "YAvailable": True, "YMileageCost": "54000", "YRemainingSeats": 4, "YAirlines": "QF", "YDirect": True,
           "JAvailable": True, "JMileageCost": "135,000", "JRemainingSeats": 0, "JAirlines": "QF, JL", "JDirect": False,
           "WAvailable": False, "WMileageCost": "0", "FAvailable": True, "FMileageCost": ""}
    opts = {o.cabin: o for o in parse_availability(row)}
    assert set(opts) == {"economy", "business"}  # first is "available" but unpriced -> skipped
    assert opts["business"].points == 135000 and opts["business"].airlines == ("QF", "JL")
    assert opts["business"].seats is None  # 0 means unknown, not "zero seats"


def test_fixture_search_filters_program_and_cabin():
    opts = FixtureSource(DATA).search(req())
    assert opts and all(o.program == "qantas" and o.cabin == "business" for o in opts)
    assert all("2027-05-01" <= o.date <= "2027-05-31" for o in opts)
    capped = FixtureSource(DATA).search(req(max_points=130000))
    assert all(o.points <= 130000 for o in capped) and len(capped) < len(opts)


def test_ranking_and_calendar():
    opts = FixtureSource(DATA).search(req(cabins=["economy", "business"]))
    ranked = rank(opts)
    biz = [o for o in ranked if o.cabin == "business"]
    assert biz == sorted(biz, key=lambda o: (o.points, not o.direct, -(o.seats or 0), o.date))
    cal = cheapest_per_day(opts)
    assert len({(o.date, o.cabin) for o in cal}) == len(cal)


def test_validation_catches_llm_mistakes():
    bad = SearchRequest(["Adelaide"], ["HND"], "2027-05-31", "2027-05-01", ["lie-flat"])
    problems = " ".join(bad.validate())
    assert "IATA" in problems and "before" in problems and "cabin" in problems


def test_store_cache_budget_and_dedupe(tmp_path):
    store = Store(tmp_path / "f.sqlite", daily_call_limit=2)
    opts = FixtureSource(DATA).search(req())
    assert store.new_options(opts) == opts
    assert store.new_options(opts) == []  # second scan: nothing new, no alert spam
    store.put_cache("k", opts)
    assert store.get_cached("k", ttl_s=60) == opts and store.get_cached("k", ttl_s=-1) is None
    store.record_call(); store.record_call()
    with pytest.raises(RuntimeError):
        store.record_call()


def test_seats_aero_client_pagination_and_headers():
    rows = json.loads(DATA.read_text())["data"]
    pages = [{"data": rows[:10], "hasMore": True, "cursor": 111}, {"data": rows[10:], "hasMore": False, "cursor": 0}]
    seen = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, json=pages[len(seen) - 1])

    calls = []
    src = SeatsAeroSource("KEY", client=httpx.Client(transport=httpx.MockTransport(handler)), on_call=lambda: calls.append(1))
    opts = src.search(req())
    assert len(seen) == 2 and len(calls) == 2
    assert seen[0].headers["Partner-Authorization"] == "KEY"
    assert seen[0].url.params["sources"] == "qantas" and "cursor" not in seen[0].url.params
    assert seen[1].url.params["cursor"] == "111" and seen[1].url.params["skip"] == "10"
    assert opts == FixtureSource(DATA).search(req())


def test_parse_request_with_repair_round():
    bad = call("submit_search", {"origins": ["Adelaide"], "destinations": ["HND"], "start_date": "2027-05-01", "end_date": "2027-05-31", "cabins": ["business"]})
    good = call("submit_search", {"origins": ["adl"], "destinations": ["HND", "NRT"], "start_date": "2027-05-01", "end_date": "2027-05-31", "cabins": ["business"], "max_points": 150000, "min_seats": 2})
    fake = FakeProvider([bad, good])
    r = parse_request("biz to Tokyo in May for 2 under 150k", fake, today=date(2026, 12, 4))
    assert r.origins == ["ADL"] and r.min_seats == 2 and r.max_points == 150000
    assert "2026-12-04" in fake.requests[0]["system"]  # the model was told today's date
    assert "IATA" in fake.requests[1]["messages"][-1]["content"][0]["content"]  # errors fed back


def test_agent_tools_end_to_end(tmp_path):
    store = Store(tmp_path / "f.sqlite")
    watch = tmp_path / "watchlist.toml"
    tools = ToolRegistry().add(*make_tools(FixtureSource(DATA), store, watch))
    fake = FakeProvider([
        call("search_awards", {"origin": "SYD,MEL", "destination": "HND,NRT", "start_date": "2027-05-01", "end_date": "2027-05-31"}),
        call("add_to_watchlist", {"name": "Isaac's Tokyo trip", "origin": "ADL", "destination": "HND", "start_date": "2027-05-01", "end_date": "2027-05-31"}),
        say("Best: ..."),
    ])
    Agent(fake, tools, approver=allow_all).run("Tokyo in May?")
    result = fake.requests[1]["messages"][2]["content"][0]["content"]
    assert "business" in result and "confirm on qantas.com" in result
    cfg = tomllib.loads(watch.read_text())  # apostrophe in the name didn't break the TOML
    assert cfg["watch"][0]["name"] == "Isaac's Tokyo trip"


def test_cli_search_with_fixture(capsys, tmp_path):
    rc = main(["search", "SYD,MEL", "HND,NRT", "2027-05-01", "2027-05-31", "--fixture", str(DATA), "--db", str(tmp_path / "x.sqlite")])
    out = capsys.readouterr().out
    assert rc == 0 and "business" in out
