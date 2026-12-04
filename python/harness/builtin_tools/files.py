"""File tools, jailed to a workspace directory.

Design decisions worth copying (they mirror Claude Code's Read/Edit/Write):

* JAIL: every path is resolved and must stay inside the workspace. resolve()
  follows symlinks and "..", so "../../.ssh/id_rsa" or a symlink pointing
  outside is rejected. This is the minimum; a real sandbox (container/VM) is
  better - see chapter 13.
* LINE NUMBERS on read: the model can then refer to "line 42" precisely.
* PAGINATION (offset/limit) instead of dumping a 50,000-line file into context.
* EDIT BY EXACT STRING REPLACEMENT, not "rewrite the whole file": cheaper in
  output tokens, and requiring the old text to be UNIQUE prevents the model
  from editing the wrong occurrence. If it isn't unique we say so and the model
  adds surrounding lines.
* Writes and edits REQUIRE APPROVAL by default; reads are parallel-safe.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..tools import Tool, tool

MAX_READ_BYTES = 2_000_000
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build"}


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, path: str) -> Path:
        p = (self.root / path).resolve()
        if p != self.root and self.root not in p.parents:
            raise PermissionError(f"{path!r} is outside the workspace ({self.root}). Use a relative path inside it.")
        return p

    def rel(self, p: Path) -> str:
        # as_posix(): always show "/" so tool output (and what the model sees) is
        # the same on Windows as on macOS/Linux; Windows accepts "/" in paths too.
        return p.relative_to(self.root).as_posix() or "."


def make_file_tools(root: str | Path, *, writes_need_approval: bool = True) -> list[Tool]:
    ws = Workspace(root)

    @tool(parallel_safe=True)
    def read_file(path: str, offset: int = 1, limit: int = 400) -> str:
        """Read a UTF-8 text file from the workspace, with line numbers.

        Args:
            path: File path relative to the workspace root.
            offset: 1-based line number to start from (use it to page through long files).
            limit: Maximum number of lines to return.
        """
        p = ws.resolve(path)
        if not p.is_file():
            raise FileNotFoundError(f"{path} does not exist or is not a file. Try list_dir.")
        if p.stat().st_size > MAX_READ_BYTES:
            raise ValueError(f"{path} is {p.stat().st_size} bytes; too large. Use search_files to find the part you need.")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, offset)
        chunk = lines[start - 1 : start - 1 + limit]
        body = "\n".join(f"{i:>6}\t{line}" for i, line in enumerate(chunk, start))
        more = len(lines) - (start - 1 + len(chunk))
        footer = f"\n[{more} more lines; call again with offset={start + len(chunk)}]" if more > 0 else ""
        return (body or "(empty file)") + footer

    @tool(requires_approval=writes_need_approval)
    def write_file(path: str, content: str) -> str:
        """Create or overwrite a text file in the workspace. Prefer edit_file for changes to existing files.

        Args:
            path: File path relative to the workspace root. Parent folders are created.
            content: The complete new file content.
        """
        p = ws.resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        existed = p.exists()
        p.write_text(content, encoding="utf-8")
        return f"{'Overwrote' if existed else 'Created'} {ws.rel(p)} ({len(content)} chars)."

    @tool(requires_approval=writes_need_approval)
    def edit_file(path: str, old_text: str, new_text: str, replace_all: bool = False) -> str:
        """Replace an exact snippet of text in a file. old_text must match exactly (including indentation)
        and must be unique in the file unless replace_all is true. Include a few surrounding lines to make it unique.

        Args:
            path: File path relative to the workspace root.
            old_text: The exact text to find.
            new_text: The text to put in its place.
            replace_all: Replace every occurrence instead of requiring a unique match.
        """
        p = ws.resolve(path)
        src = p.read_text(encoding="utf-8")
        count = src.count(old_text)
        if count == 0:
            raise ValueError("old_text not found. Read the file again and copy the text exactly (whitespace matters).")
        if count > 1 and not replace_all:
            raise ValueError(f"old_text appears {count} times. Add surrounding lines so it is unique, or set replace_all.")
        p.write_text(src.replace(old_text, new_text) if replace_all else src.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {ws.rel(p)}: replaced {count if replace_all else 1} occurrence(s)."

    @tool(parallel_safe=True)
    def list_dir(path: str = ".", recursive: bool = False, max_entries: int = 300) -> str:
        """List files and folders in the workspace (skips .git, node_modules, virtualenvs).

        Args:
            path: Folder relative to the workspace root.
            recursive: Walk subfolders too.
            max_entries: Stop after this many entries.
        """
        base = ws.resolve(path)
        if not base.is_dir():
            raise NotADirectoryError(f"{path} is not a directory")
        out: list[str] = []
        if recursive:
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for f in sorted(filenames):
                    out.append(ws.rel(Path(dirpath) / f))
                    if len(out) >= max_entries:
                        return "\n".join(out) + f"\n[stopped at {max_entries} entries]"
        else:
            for child in sorted(base.iterdir()):
                if child.name in SKIP_DIRS:
                    continue
                out.append(ws.rel(child) + ("/" if child.is_dir() else ""))
        return "\n".join(out) or "(empty)"

    @tool(parallel_safe=True)
    def search_files(pattern: str, path: str = ".", glob: str = "*", max_matches: int = 100) -> str:
        """Search file contents with a regular expression (like grep -n). Returns path:line: text.

        Args:
            pattern: Python regular expression to search for.
            path: Folder to search, relative to the workspace root.
            glob: Only search files whose name matches this glob, e.g. "*.py".
            max_matches: Stop after this many matches.
        """
        rx = re.compile(pattern)
        base = ws.resolve(path)
        hits: list[str] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for f in filenames:
                fp = Path(dirpath) / f
                if not fp.match(glob) or fp.stat().st_size > MAX_READ_BYTES:
                    continue
                try:
                    for n, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), 1):
                        if rx.search(line):
                            hits.append(f"{ws.rel(fp)}:{n}: {line.strip()[:200]}")
                            if len(hits) >= max_matches:
                                return "\n".join(hits) + "\n[more matches not shown]"
                except (UnicodeDecodeError, PermissionError):
                    continue
        return "\n".join(hits) or "No matches."

    return [read_file, write_file, edit_file, list_dir, search_files]
