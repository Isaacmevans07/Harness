from pathlib import Path

import httpx
import pytest

from harness.providers.base import ModelResponse, Usage
from harness.providers.fake import FakeProvider
from property_finder.judge import JudgeCache, judge_listing, supported
from property_finder.models import Criteria, Listing
from property_finder.pipeline import run
from property_finder.price import budget_fit, parse_price
from property_finder.sources import CSVSource, DomainSource, map_domain_listing

DATA = Path(__file__).resolve().parents[1] / "data" / "sample_listings.csv"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("$650,000", (650000, 650000)),
        ("$650,000 - $700,000", (650000, 700000)),
        ("$650k-$700k", (650000, 700000)),
        ("Offers over $600,000", (600000, None)),
        ("$600,000+", (600000, None)),
        ("From $599k", (599000, None)),
        ("Under $700k", (None, 700000)),
        ("Offers below $700,000", (None, 700000)),
        ("$1.2m", (1200000, 1200000)),
        ("$1.25 million", (1250000, 1250000)),
        ("Auction Sat 14 Dec 11am", (None, None)),
        ("Contact Agent", (None, None)),
        ("$550 per week", (None, None)),
        ("Best offers by 5pm Monday", (None, None)),
        ("", (None, None)),
    ],
)
def test_parse_price(text, expected):
    assert parse_price(text) == expected


def test_budget_fit():
    assert budget_fit(600000, 640000, 650000) == "within"
    assert budget_fit(640000, 700000, 650000) == "stretch"  # top of range is >5% over
    assert budget_fit(680000, 680000, 650000) == "stretch"
    assert budget_fit(720000, 720000, 650000) == "over"
    assert budget_fit(None, None, 650000) == "unknown"
    assert budget_fit(None, 600000, 650000) == "within"


def criteria(**kw):
    base = dict(budget_max=650000, suburbs=["Prospect", "Kilburn", "Enfield", "Woodville", "Mile End", "Plympton", "Elizabeth"],
                min_bedrooms=3, anchor_lat=-34.9285, anchor_lon=138.6007, max_distance_km=12,
                must_have=["no major renovation needed"], nice_to_have=["north-facing living or backyard"])
    return Criteria(**{**base, **kw})


def fake_judge():
    """Answers by keyword so the test is deterministic, and returns evidence quotes from the text."""
    def step(messages, tools):
        listing_text = messages[0]["content"][0]["text"]
        reno = "major work" in listing_text or "Renovator" in listing_text
        north = "north" in listing_text.lower()
        features = [
            {"feature": "no major renovation needed", "verdict": "no" if reno else "yes",
             "evidence": "needing major work" if reno else ("move in" if "move in" in listing_text else "")},
            {"feature": "north-facing living or backyard", "verdict": "yes" if north else "unknown",
             "evidence": "North-facing backyard" if "North-facing backyard" in listing_text else ("faces north" if north else "")},
        ]
        flags = ["cracking noted"] if "cracking" in listing_text else []
        return ModelResponse([{"type": "tool_use", "id": "j", "name": "record_assessment",
                               "input": {"features": features, "red_flags": flags, "summary": "ok"}}], "tool_use", Usage(10, 10), "fake")
    return FakeProvider([step] * 50)


def test_evidence_guard_downgrades_unsupported_claims():
    L = Listing(id="x", address="a", suburb="Prospect", description="Tidy home close to shops.")
    fake = FakeProvider([ModelResponse([{"type": "tool_use", "id": "j", "name": "record_assessment", "input": {
        "features": [{"feature": "north-facing living or backyard", "verdict": "yes", "evidence": "sunny north aspect rear garden"}],
        "red_flags": [], "summary": "s"}}], "tool_use")])
    j = judge_listing(L, criteria(must_have=[]), fake)
    assert j.features["north-facing living or backyard"] == "unknown"  # quote isn't in the text: no credit
    assert supported("close to shops", L.description) and not supported("sunny north aspect", L.description)


def test_pipeline_end_to_end(tmp_path):
    report = run(criteria(), CSVSource(DATA), fake_judge(), cache=JudgeCache(tmp_path / "c.json"))
    names = [s.listing.address for s in report.shortlist]
    reasons = {s.listing.address: s.excluded for s in report.excluded}
    assert "3 Demo Avenue" in reasons and "must-have" in reasons["3 Demo Avenue"]  # renovator excluded by LLM judge
    assert "over budget" in reasons["6 Example Lane"]  # $720k
    assert "2 bed" in reasons["2 Fixture Way"]  # 2 bedrooms
    assert "km from" in reasons["120 Stub Street"]  # Elizabeth is > 12 km
    assert names[0] in {"14 Sample Street", "9/27 Test Road", "5 Dummy Drive"}
    assert "41 Placeholder Parade" in names  # auction: price unknown but not excluded
    assert "Not financial advice" in report.markdown and "| 1 |" in report.markdown
    # judged only the listings that survived the cheap filters
    assert report.judged == len(report.shortlist) + sum("must-have" in s.excluded for s in report.excluded)


def test_judge_cache_avoids_repeat_calls(tmp_path):
    cache = JudgeCache(tmp_path / "c.json")
    judge = fake_judge()
    run(criteria(), CSVSource(DATA), judge, cache=cache)
    n = len(judge.requests)
    run(criteria(), CSVSource(DATA), judge, cache=JudgeCache(tmp_path / "c.json"))
    assert len(judge.requests) == n  # second run: all cache hits


def test_domain_mapping_and_client():
    item = {"type": "PropertyListing", "listing": {"id": 42, "priceDetails": {"displayPrice": "Offers over $600k"},
            "propertyDetails": {"propertyType": "House", "bedrooms": 3, "bathrooms": 1, "carspaces": 1, "landArea": 500,
                                "suburb": "PROSPECT", "postcode": "5082", "displayableAddress": "1 Fake St, Prospect",
                                "latitude": -34.88, "longitude": 138.59},
            "headline": "h", "summaryDescription": "d", "listingSlug": "1-fake-st-prospect-sa-5082-42"}}
    L = map_domain_listing(item)
    assert L.suburb == "Prospect" and L.price_min == 600000 and L.url.endswith("-42")
    assert map_domain_listing({"type": "Project", "listing": {}}) is None

    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        if "connect/token" in str(r.url):
            return httpx.Response(200, json={"access_token": "T", "expires_in": 3600})
        return httpx.Response(200, json=[item])

    src = DomainSource("id", "secret", client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = src.fetch(criteria(suburbs=["Prospect", "Enfield"]))
    assert len(out) == 1  # same listing from two searches is de-duplicated
    token_calls = [c for c in calls if "connect/token" in str(c.url)]
    assert len(token_calls) == 1  # token reused
    search = [c for c in calls if "_search" in str(c.url)][0]
    assert search.headers["authorization"] == "Bearer T"
