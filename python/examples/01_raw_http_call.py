"""01 - Talk to a model with nothing but HTTP. (Chapter 03)

Every SDK, framework and harness reduces to this: POST some JSON, get JSON back.

    uv run python examples/01_raw_http_call.py ollama      # free, local (needs Ollama running + a pulled model)
    uv run python examples/01_raw_http_call.py anthropic   # needs ANTHROPIC_API_KEY (pay per token)
    uv run python examples/01_raw_http_call.py gemini      # needs GEMINI_API_KEY (free tier)

Read the printed JSON carefully: the `usage` block is what you pay for, and
`stop_reason` / `finish_reason` tells the harness what to do next.
"""

import json
import os
import sys

import httpx

from harness.cli import load_dotenv

# Read API keys from the repo's .env (like the other examples do), so you never
# have to paste a key into code. Real environment variables still win.
load_dotenv()

QUESTION = "In one sentence: what is an AI agent harness?"


def anthropic() -> dict:
    r = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": os.environ.get("MODEL", "claude-haiku-5-5"),
            "max_tokens": 200,
            "system": "You are concise.",  # instructions live OUTSIDE the messages list
            "messages": [{"role": "user", "content": QUESTION}],
        },
        timeout=60,
    )
    return r.json()


def openai_compatible(base_url: str, model: str, key: str = "") -> dict:
    r = httpx.post(
        f"{base_url}/chat/completions",
        headers={"authorization": f"Bearer {key}"} if key else {},
        json={
            "model": model,
            # Thinking models (Gemini 3.x, Qwen 3.5) spend hidden reasoning tokens out of
            # this same budget; 200 cut the answer off (finish_reason "length").
            "max_tokens": 1000,
            "messages": [
                {"role": "system", "content": "You are concise."},  # system is just another message here
                {"role": "user", "content": QUESTION},
            ],
        },
        timeout=120,
    )
    return r.json()


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "ollama"
    if which == "anthropic":
        data = anthropic()
    elif which == "gemini":
        data = openai_compatible(
            "https://generativelanguage.googleapis.com/v1beta/openai",
            os.environ.get("MODEL", "gemini-3.8-flash"),
            os.environ["GEMINI_API_KEY"],
        )
    else:
        data = openai_compatible("http://localhost:11434/v1", os.environ.get("MODEL", "qwen3.5:9b"))
    print(json.dumps(data, indent=2))
