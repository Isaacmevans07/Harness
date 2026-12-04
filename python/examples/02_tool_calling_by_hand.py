"""02 - Tool calling, one round trip, by hand. (Chapter 03)

Watch the exact JSON that goes back and forth when a model "uses a tool":

  1. We send the question + a tool DESCRIPTION (name, description, JSON schema).
  2. The model replies with stop_reason "tool_use" and a tool_use block:
     "please call get_points_balance with {...}". It has run NOTHING.
  3. WE run the function and send a tool_result block with the same id.
  4. The model writes the final answer using that result.

Uses the Anthropic message format. By default it talks to Ollama's
Anthropic-compatible endpoint (free); set ANTHROPIC_API_KEY to use Claude.

    uv run python examples/02_tool_calling_by_hand.py
"""

import json
import os

import httpx

if os.environ.get("ANTHROPIC_API_KEY"):
    URL, KEY, MODEL = "https://api.anthropic.com", os.environ["ANTHROPIC_API_KEY"], "claude-haiku-5-5"
else:
    URL, KEY, MODEL = "http://localhost:11434", "ollama", os.environ.get("MODEL", "qwen3.5:9b")

TOOLS = [
    {
        "name": "get_points_balance",
        "description": "Return the current frequent flyer points balance for a loyalty program.",
        "input_schema": {
            "type": "object",
            "properties": {"program": {"type": "string", "enum": ["qantas", "velocity"]}},
            "required": ["program"],
        },
    }
]


def get_points_balance(program: str) -> str:  # pretend this calls a real API
    return json.dumps({"program": program, "balance": 182_450})


def post(messages: list) -> dict:
    body = {"model": MODEL, "max_tokens": 500, "tools": TOOLS, "messages": messages}
    print("\n>>> REQUEST messages:\n" + json.dumps(messages, indent=2))
    r = httpx.post(
        f"{URL}/v1/messages",
        headers={"x-api-key": KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json=body,
        timeout=120,
    )
    r.raise_for_status()
    data = r.json()
    print("<<< RESPONSE:\n" + json.dumps({k: data[k] for k in ("content", "stop_reason", "usage") if k in data}, indent=2))
    return data


messages = [{"role": "user", "content": "How many Qantas points do I have? Then tell me if that's enough for 120,000."}]
reply = post(messages)
messages.append({"role": "assistant", "content": reply["content"]})  # ALWAYS append the model's turn verbatim

if reply["stop_reason"] == "tool_use":
    results = []
    for block in reply["content"]:
        if block["type"] == "tool_use":
            output = get_points_balance(**block["input"])  # the harness executes, not the model
            results.append({"type": "tool_result", "tool_use_id": block["id"], "content": output})
    messages.append({"role": "user", "content": results})  # results go back in a USER turn
    final = post(messages)
    print("\nFINAL ANSWER:", "".join(b.get("text", "") for b in final["content"]))
else:
    print("\nThe model answered without the tool (small local models sometimes do - try a bigger one).")
