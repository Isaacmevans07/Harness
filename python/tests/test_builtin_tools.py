import sys

import httpx
import pytest

from harness import ToolRegistry
from harness.builtin_tools import make_file_tools, make_memory_tools, make_shell_tool, make_web_tools
from harness.builtin_tools.web import html_to_text


@pytest.fixture
def files(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n\nprint(add(1, 2))\n")
    return ToolRegistry().add(*make_file_tools(tmp_path, writes_need_approval=False)), tmp_path


def test_read_with_line_numbers_and_paging(files):
    reg, _ = files
    out = reg.execute("read_file", {"path": "src/app.py", "limit": 2}).content
    assert "     1\tdef add(a, b):" in out and "offset=3" in out


def test_workspace_jail(files, tmp_path):
    reg, _ = files
    for bad in ("../secret.txt", "/etc/passwd", "src/../../x"):
        out = reg.execute("read_file", {"path": bad})
        assert out.is_error and "outside the workspace" in out.content


def test_edit_requires_unique_match(files):
    reg, root = files
    (root / "dup.txt").write_text("x\nx\n")
    assert "appears 2 times" in reg.execute("edit_file", {"path": "dup.txt", "old_text": "x", "new_text": "y"}).content
    assert not reg.execute("edit_file", {"path": "src/app.py", "old_text": "a + b", "new_text": "a + b  # sum"}).is_error
    assert "# sum" in (root / "src" / "app.py").read_text()


def test_search_and_list(files):
    reg, _ = files
    assert "src/app.py:1:" in reg.execute("search_files", {"pattern": r"def \w+"}).content
    assert "src/app.py" in reg.execute("list_dir", {"recursive": True}).content


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell syntax")
def test_shell_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_SECRET_TOKEN", "hunter2")
    reg = ToolRegistry().add(make_shell_tool(tmp_path, needs_approval=False))
    ok = reg.execute("run_command", {"command": "echo hello && echo \"[$MY_SECRET_TOKEN]\""})
    assert not ok.is_error and "hello" in ok.content and "[]" in ok.content  # secret not passed through
    fail = reg.execute("run_command", {"command": "exit 3"})
    assert fail.is_error and "exit code: 3" in fail.content
    blocked = reg.execute("run_command", {"command": "rm -rf ~"})
    assert blocked.is_error and "Refused" in blocked.content
    t = reg.execute("run_command", {"command": "sleep 5", "timeout_seconds": 1})
    assert t.is_error and "Timed out" in t.content


def test_memory_tools(tmp_path):
    reg = ToolRegistry().add(*make_memory_tools(tmp_path / "mem.jsonl"))
    reg.execute("remember", {"note": "Isaac prefers aisle seats on long-haul flights", "tags": "travel"})
    reg.execute("remember", {"note": "Budget for a first home is still being decided"})
    out = reg.execute("recall", {"query": "seat preference flights"}).content
    assert "aisle" in out.splitlines()[0]
    mem_id = out.split("]")[0].strip("[")
    reg.execute("forget", {"memory_id": mem_id})
    assert "aisle" not in reg.execute("recall", {"query": "aisle"}).content


def test_html_to_text_strips_noise():
    title, text, links = html_to_text("<html><head><title>T</title><script>evil()</script></head><body><nav>menu</nav><h2>Hi</h2><p>Body <a href='/x'>link</a></p></body></html>")
    assert title == "T" and "## Hi" in text and "evil" not in text and "menu" not in text and links == [("link", "/x")]


def test_fetch_url_allow_list_and_wrapping():
    html = "<html><title>Listing</title><body><p>3 bed house</p></body></html>"
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, html=html)))
    reg = ToolRegistry().add(*make_web_tools(allowed_domains=["example.com"], client=client))
    ok = reg.execute("fetch_url", {"url": "https://www.example.com/a"}).content
    assert "3 bed house" in ok and "untrusted web content" in ok
    bad = reg.execute("fetch_url", {"url": "https://evil.test/a"})
    assert bad.is_error and "allow-list" in bad.content
    assert reg.execute("fetch_url", {"url": "file:///etc/passwd"}).is_error


def test_load_dotenv_handles_comments_and_quotes(tmp_path, monkeypatch):
    from harness.cli import load_dotenv

    for k in ("A_KEY", "B_KEY", "C_KEY"):
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / ".env"
    env.write_text('A_KEY=            # empty with a comment\nB_KEY=abc   # note\nC_KEY="x # y"\n')
    load_dotenv(str(env))
    import os

    assert "A_KEY" not in os.environ and os.environ["B_KEY"] == "abc" and os.environ["C_KEY"] == "x # y"
