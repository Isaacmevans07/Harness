"""Notifications: terminal output, or a push to your phone via ntfy.sh.

ntfy.sh is a free, simple pub/sub push service: install the ntfy app, subscribe
to a topic, and any HTTP POST to https://ntfy.sh/<topic> appears on your phone.
Topics are public by name, so pick a long random one and send nothing sensitive
(no account numbers, no booking references). Self-host ntfy for privacy.
"""

from __future__ import annotations

import os

import httpx

from .models import AwardOption


def format_alert(options: list[AwardOption], limit: int = 8) -> str:
    lines = [o.line() for o in options[:limit]]
    if len(options) > limit:
        lines.append(f"... and {len(options) - limit} more")
    return "\n".join(lines)


def notify(options: list[AwardOption], *, title: str = "New reward seats") -> None:
    if not options:
        return
    body = format_alert(options)
    print(f"\n=== {title} ({len(options)}) ===\n{body}")
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        try:
            httpx.post(f"https://ntfy.sh/{topic}", content=body.encode(), headers={"Title": title}, timeout=10)
        except httpx.HTTPError as e:  # an alert failure must never crash the scan
            print(f"(push notification failed: {e})")
