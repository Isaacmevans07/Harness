"""08 - Use `claude -p` from a script for structured extraction on your Pro plan. (Chapter 07)

`claude -p` with `--json-schema` returns JSON that matches YOUR schema in the
`structured_output` field. That turns Claude into a reliable function:
text in, typed data out. Perfect for pipelines like "read 40 property
descriptions and pull out features".

    uv run python examples/08_claude_p_from_python.py
"""

import json
import os
import subprocess
import tempfile

SCHEMA = {
    "type": "object",
    "properties": {
        "bedrooms": {"type": ["integer", "null"]},
        # null (not 0) when the listing doesn't mention parking: "no info" != "no parking".
        "parking_spaces": {"type": ["integer", "null"], "minimum": 0,
                           "description": "Off-street car spaces (garage, carport, driveway); null if not mentioned"},
        "north_facing_living": {"type": "string", "enum": ["yes", "no", "unknown"]},
        "renovation_needed": {"type": "string", "enum": ["none", "cosmetic", "major", "unknown"]},
        "red_flags": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "string", "description": "Short quotes from the text supporting the answers"},
    },
    "required": ["bedrooms", "parking_spaces", "north_facing_living", "renovation_needed", "red_flags", "evidence"],
}

DESCRIPTION = """Charming 1950s solid brick home on 650sqm. Three generous bedrooms, original kitchen
ready for your personal touch, sun-drenched north-facing lounge opening to the rear garden.
Some cracking noted in the laundry. Walk to Prospect Road cafes and the tram."""


def extract(text: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # use the Pro login
    with tempfile.TemporaryDirectory() as cwd:  # don't load this repo's CLAUDE.md, hooks or MCP servers
        proc = subprocess.run(
            [
                "claude", "-p",
                "--output-format", "json",
                "--model", "haiku",  # cheapest model is plenty for extraction; saves your Pro limits
                "--tools", "",
                "--json-schema", json.dumps(SCHEMA),
                "--no-session-persistence",
                "Extract the requested fields from this property listing. Use unknown when the text doesn't say.\n\n" + text,
            ],
            capture_output=True, text=True, timeout=300, cwd=cwd, env=env,
        )
    data = json.loads(proc.stdout)
    if data.get("is_error") or "structured_output" not in data:
        raise RuntimeError(f"no structured output: {data.get('result') or proc.stderr}")
    return data["structured_output"]


if __name__ == "__main__":
    print(json.dumps(extract(DESCRIPTION), indent=2))
