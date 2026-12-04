from typing import Literal, TypedDict

from harness.tools import ToolRegistry, build_schema, clip, parse_docstring, tool


def test_schema_from_hints_and_docstring():
    def search(query: str, limit: int = 5, mode: Literal["fast", "deep"] = "fast", tags: list[str] | None = None) -> str:
        """Search things.

        Args:
            query: What to look for.
            limit: Max results,
                at most 50.
        """
        return ""

    s = build_schema(search)
    assert s["required"] == ["query"]
    assert s["properties"]["query"] == {"type": "string", "description": "What to look for."}
    assert s["properties"]["limit"]["type"] == "integer"
    assert s["properties"]["limit"]["default"] == 5
    assert s["properties"]["limit"]["description"] == "Max results, at most 50."
    assert s["properties"]["mode"]["enum"] == ["fast", "deep"]
    assert s["properties"]["tags"] == {"type": "array", "items": {"type": "string"}}
    assert s["additionalProperties"] is False


def test_typeddict_schema():
    class Job(TypedDict):
        agent: str
        task: str

    def run(jobs: list[Job]) -> str:
        return ""

    items = build_schema(run)["properties"]["jobs"]["items"]
    assert items["type"] == "object" and items["required"] == ["agent", "task"]


def test_parse_docstring_description_only():
    desc, params = parse_docstring("Just a description.\n\nMore detail.")
    assert desc == "Just a description.\n\nMore detail." and params == {}


def make_registry():
    @tool
    def add(a: int, b: int) -> int:
        """Add two integers."""
        return a + b

    @tool
    def boom(x: str) -> str:
        """Always fails."""
        raise FileNotFoundError(f"no such file: {x}")

    @tool
    def as_dict() -> dict:
        """Returns a dict."""
        return {"ok": True}

    return ToolRegistry().add(add, boom, as_dict)


def test_execute_success_and_coercion():
    r = make_registry()
    assert r.execute("add", {"a": 2, "b": 3}).content == "5"
    assert r.execute("add", {"a": "2", "b": "40"}).content == "42"  # small models send strings


def test_execute_errors_are_results_not_exceptions():
    r = make_registry()
    out = r.execute("boom", {"x": "a.txt"})
    assert out.is_error and "FileNotFoundError" in out.content and "a.txt" in out.content
    unknown = r.execute("nope", {})
    assert unknown.is_error and "add" in unknown.content  # lists available tools
    missing = r.execute("add", {"a": 1})
    assert missing.is_error and "b" in missing.content
    extra = r.execute("add", {"a": 1, "b": 2, "c": 3})
    assert extra.is_error and "c" in extra.content
    invalid = r.execute("add", {"__invalid_arguments__": "bad json"})
    assert invalid.is_error and invalid.content == "bad json"


def test_non_string_results_are_json():
    assert '"ok": true' in make_registry().execute("as_dict", {}).content


def test_clip_keeps_head_and_tail():
    s = "A" * 1000 + "B" * 1000
    c = clip(s, 200)
    assert c.startswith("A") and c.endswith("B") and "omitted" in c


def test_invalid_tool_names_rejected():
    import pytest

    @tool(name="has.dot")
    def f() -> str:
        """x"""
        return ""

    with pytest.raises(ValueError):
        ToolRegistry().add(f)
