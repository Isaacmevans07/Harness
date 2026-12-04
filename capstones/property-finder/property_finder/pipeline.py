"""The workflow: collect -> filter -> judge (parallel LLM) -> score -> report."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from harness.messages import text
from harness.providers.base import Provider

from .judge import JudgeCache, judge_all
from .models import Criteria, Listing, Scored
from .scoring import hard_filter, score


class ListingSource(Protocol):
    name: str

    def fetch(self, criteria: Criteria) -> list[Listing]: ...


@dataclass
class RunReport:
    shortlist: list[Scored]
    excluded: list[Scored]
    judged: int
    markdown: str = ""
    notes: list[str] = field(default_factory=list)


def run(criteria: Criteria, source: ListingSource, judge: Provider | None, *, cache: JudgeCache | None = None, writer: Provider | None = None, top: int = 10, max_workers: int = 4) -> RunReport:
    listings = source.fetch(criteria)
    survivors: list[tuple[Listing, str, float | None]] = []
    excluded: list[Scored] = []
    for lst in listings:
        reason, fit, dist = hard_filter(lst, criteria)
        if reason:
            excluded.append(Scored(lst, fit, dist, None, -1, [], excluded=reason))
        else:
            survivors.append((lst, fit, dist))

    # Only listings that pass the cheap deterministic filters reach the (paid) LLM judge.
    judgements = judge_all([s[0] for s in survivors], criteria, judge, cache=cache, max_workers=max_workers) if judge else {}
    scored = [score(lst, criteria, fit, dist, judgements.get(lst.id)) for lst, fit, dist in survivors]
    excluded += [s for s in scored if s.excluded]
    ranked = sorted((s for s in scored if not s.excluded), key=lambda s: -s.score)
    report = RunReport(ranked[:top], excluded, judged=len(judgements))
    report.markdown = to_markdown(criteria, report, len(listings))
    if writer and ranked:
        report.markdown = overview(writer, criteria, ranked[:5]) + "\n\n" + report.markdown
    return report


def to_markdown(c: Criteria, r: RunReport, total: int) -> str:
    lines = [
        f"# Property shortlist ({date.today().isoformat()})",
        f"Budget ${c.budget_max:,} | {total} listings checked | {len(r.shortlist)} shortlisted | {len(r.excluded)} excluded | {r.judged} judged by LLM",
        "",
        "| # | Score | Address | Price | Bed/Bath/Car | Fit | Distance |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, s in enumerate(r.shortlist, 1):
        L = s.listing
        dist = f"{s.distance_km:.1f} km" if s.distance_km is not None else "-"
        lines.append(f"| {i} | {s.score:.1f} | [{L.address}]({L.url}) | {L.price_display or '?'} | {L.bedrooms}/{L.bathrooms}/{L.carspaces} | {s.budget_fit} | {dist} |")
    lines.append("")
    for i, s in enumerate(r.shortlist, 1):
        lines.append(f"**{i}. {s.listing.address}** - " + "; ".join(s.reasons))
        if s.judgement and s.judgement.summary:
            lines.append(f"  _{s.judgement.summary}_")
    if r.excluded:
        lines += ["", "<details><summary>Excluded</summary>", ""]
        lines += [f"- {s.listing.address}: {s.excluded}" for s in r.excluded]
        lines += ["", "</details>"]
    lines += ["", "_Automated shortlist from listing text. Not financial advice. Inspect properties and verify details with the agent, a building inspection and a conveyancer._"]
    return "\n".join(lines)


def overview(writer: Provider, c: Criteria, top: list[Scored]) -> str:
    facts = "\n".join(f"- {s.listing.address} | {s.listing.price_display} | score {s.score} | {'; '.join(s.reasons)}" for s in top)
    resp = writer.complete(
        system="You write a short, plain-English overview of a property shortlist for a first-home buyer. Use only the facts given. No financial advice.",
        messages=[{"role": "user", "content": [text(f"Budget ${c.budget_max:,}. Must-haves: {c.must_have}.\nTop listings:\n{facts}\n\nWrite 4-6 sentences.")]}],
        tools=[],
        max_tokens=500,
    )
    return "## Overview\n" + "".join(b["text"] for b in resp.content if b["type"] == "text")
