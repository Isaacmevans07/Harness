"""Runs a real headless Chromium against a local HTML file (no network)."""

import pytest

pytest.importorskip("playwright")

from harness import ToolRegistry  # noqa: E402
from harness.builtin_tools.browser import BrowserSession, make_browser_tools  # noqa: E402

PAGE = """<!doctype html><html><head><title>Award search</title></head><body>
<h1>Find reward seats</h1>
<label for="to">Destination</label><input id="to" type="text">
<button onclick="document.getElementById('out').textContent='Results for ' + document.getElementById('to').value">Search</button>
<p id="out" role="status"></p>
</body></html>"""


def test_snapshot_fill_click(tmp_path):
    page = tmp_path / "search.html"
    page.write_text(PAGE)
    session = BrowserSession(headless=True, min_delay_s=0)
    try:
        reg = ToolRegistry().add(*make_browser_tools(session))
        try:
            snap = reg.execute("browser_open", {"url": page.as_uri()})
        except Exception as e:  # pragma: no cover
            pytest.skip(f"browser unavailable: {e}")
        if snap.is_error and ("Executable doesn't exist" in snap.content or "install" in snap.content.lower()):
            pytest.skip("Chromium not installed: uv run playwright install chromium")
        assert 'heading "Find reward seats"' in snap.content
        assert 'textbox "Destination"' in snap.content
        reg.execute("browser_fill", {"role": "textbox", "name": "Destination", "text": "Tokyo"})
        after = reg.execute("browser_click", {"role": "button", "name": "Search"}).content
        assert "Results for Tokyo" in after
    finally:
        session.close()
