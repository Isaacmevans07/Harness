"""Browser tools built on Playwright (optional: uv sync --extra browser && uv run playwright install chromium).

HOW AGENTS "SEE" A WEB PAGE
Three approaches, from cheapest to most general:
  1. Text extraction (web.fetch_url) - no JavaScript, fails on modern apps.
  2. ACCESSIBILITY SNAPSHOT - the browser's accessibility tree, i.e. what a
     screen reader sees: roles (button, link, textbox), names ("Search
     flights") and values, as compact YAML. Cheap, structured and robust.
     This is what Playwright MCP uses, and what we use below.
  3. Screenshots + a vision model clicking coordinates ("computer use").
     Works on anything (canvas, desktop apps) but is slower and pricier.

We act on elements by ROLE + accessible NAME (page.get_by_role("button",
name="Search")), the same locator strategy Playwright recommends for tests.
It survives CSS/class changes that break brittle CSS selectors.

RULES FOR AGENTS THAT BROWSE (chapter 13): only sites you are allowed to
automate, human speed, never solve CAPTCHAs or dodge bot detection, never
type passwords for the agent - log in yourself in a persistent profile -
and treat every page as untrusted input.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from ..tools import Tool, tool

Role = Literal["button", "link", "textbox", "combobox", "checkbox", "radio", "option", "tab", "menuitem", "searchbox", "heading", "cell", "row"]


class BrowserSession:
    """One browser + one page, created lazily on first use and shared by the tools."""

    def __init__(
        self,
        *,
        headless: bool = False,
        profile_dir: str | Path | None = None,
        allowed_domains: list[str] | None = None,
        min_delay_s: float = 1.0,
    ):
        self.headless = headless
        self.profile_dir = Path(profile_dir).expanduser() if profile_dir else None
        self.allowed_domains = allowed_domains
        self.min_delay_s = min_delay_s  # be polite: humans don't click 20 times a second
        self._pw = None
        self._ctx = None
        self.page = None
        self._last = 0.0

    def _ensure(self):
        if self.page is not None:
            return self.page
        from playwright.sync_api import sync_playwright  # imported lazily: optional dependency

        self._pw = sync_playwright().start()
        if self.profile_dir:
            # A PERSISTENT profile keeps cookies/logins between runs. Log in once by
            # hand in the window that opens; the agent then reuses your session
            # without ever seeing your password.
            self._ctx = self._pw.chromium.launch_persistent_context(str(self.profile_dir), headless=self.headless)
        else:
            browser = self._pw.chromium.launch(headless=self.headless)
            self._ctx = browser.new_context()
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        return self.page

    def _pace(self) -> None:
        wait = self.min_delay_s - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def check_url(self, url: str) -> None:
        host = (urlparse(url).hostname or "").lower()
        if self.allowed_domains and not any(host == d or host.endswith("." + d) for d in self.allowed_domains):
            raise PermissionError(f"{host} is not in the browser allow-list {self.allowed_domains}")

    def close(self) -> None:
        if self._ctx:
            self._ctx.close()
        if self._pw:
            self._pw.stop()
        self.page = self._ctx = self._pw = None


def make_browser_tools(session: BrowserSession, *, max_snapshot_chars: int = 15_000) -> list[Tool]:
    def snap() -> str:
        page = session._ensure()
        s = page.locator("body").aria_snapshot()
        if len(s) > max_snapshot_chars:
            s = s[:max_snapshot_chars] + f"\n[snapshot truncated at {max_snapshot_chars} chars]"
        return f"URL: {page.url}\nTitle: {page.title()}\n\n{s}"

    @tool(max_output_chars=max_snapshot_chars + 500)
    def browser_open(url: str) -> str:
        """Open a URL in the browser and return an accessibility snapshot of the page.

        Args:
            url: Full http(s) or file URL to open.
        """
        session.check_url(url)
        page = session._ensure()
        session._pace()
        page.goto(url, wait_until="domcontentloaded")
        session.check_url(page.url)  # redirects too
        return snap()

    @tool(max_output_chars=max_snapshot_chars + 500)
    def browser_snapshot() -> str:
        """Return the accessibility snapshot (roles, names, values) of the current page."""
        return snap()

    @tool(max_output_chars=max_snapshot_chars + 500)
    def browser_click(role: Role, name: str, exact: bool = False) -> str:
        """Click an element found by its accessibility role and name (as shown in the snapshot).

        Args:
            role: The element's role, e.g. button or link.
            name: The element's accessible name, e.g. "Search flights".
            exact: Require an exact (case-sensitive, whole-string) name match.
        """
        page = session._ensure()
        session._pace()
        page.get_by_role(role, name=name, exact=exact).first.click(timeout=10_000)
        page.wait_for_load_state("domcontentloaded")
        session.check_url(page.url)
        return snap()

    @tool(max_output_chars=max_snapshot_chars + 500)
    def browser_fill(role: Role, name: str, text: str, press_enter: bool = False) -> str:
        """Type text into a field found by role and name (replaces its current value).

        Args:
            role: Usually textbox, searchbox or combobox.
            name: The field's accessible name (its label).
            text: Text to type. Never use this for passwords or payment details.
            press_enter: Press Enter afterwards (e.g. to submit a search).
        """
        page = session._ensure()
        session._pace()
        loc = page.get_by_role(role, name=name).first
        loc.fill(text, timeout=10_000)
        if press_enter:
            loc.press("Enter")
            page.wait_for_load_state("domcontentloaded")
        return snap()

    @tool(parallel_safe=False)
    def browser_screenshot(path: str = "screenshot.png") -> str:
        """Save a screenshot of the current page (for you, the human, to inspect later).

        Args:
            path: Where to save the PNG.
        """
        page = session._ensure()
        page.screenshot(path=path, full_page=True)
        return f"Saved screenshot to {path}"

    return [browser_open, browser_snapshot, browser_click, browser_fill, browser_screenshot]
