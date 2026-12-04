import json
import os
import stat
import sys
import textwrap

import httpx
import pytest

from harness.messages import tool_result, tool_use, user
from harness.providers import get_provider
from harness.providers.anthropic_api import AnthropicProvider
from harness.providers.base import ProviderError
from harness.providers.claude_cli import ClaudeCLIProvider
from harness.providers.openai_compat import OpenAICompatProvider, from_openai_response, to_openai_messages
from harness.providers.prompted import parse_reply, render_transcript
from harness.providers.router import FallbackProvider
from harness.providers.fake import FakeProvider, say

TOOLS = [{"name": "add", "description": "Add", "input_schema": {"type": "object", "properties": {"a": {"type": "integer"}}}}]


def test_spec_parsing_keeps_colons_in_model_names():
    p = get_provider("ollama:qwen3.5:9b")
    assert p.name == "ollama" and p.model == "qwen3.5:9b"
    assert isinstance(get_provider("claude-cli:opus"), ClaudeCLIProvider)
    assert isinstance(get_provider("ollama:a,ollama:b"), FallbackProvider)
    with pytest.raises(ValueError):
        get_provider("nonsense:model")


def test_openai_message_translation():
    msgs = [
        user("add 2+2"),
        {"role": "assistant", "content": [{"type": "text", "text": "ok"}, tool_use("add", {"a": 2}, id="c1")]},
        {"role": "user", "content": [tool_result("c1", "4"), {"type": "text", "text": "thanks"}]},
    ]
    out = to_openai_messages("be nice", msgs)
    assert out[0] == {"role": "system", "content": "be nice"}
    assert out[2]["tool_calls"][0]["function"] == {"name": "add", "arguments": '{"a": 2}'}
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": "4"}
    assert out[4] == {"role": "user", "content": "thanks"}


def test_openai_response_parsing_and_bad_json():
    data = {
        "choices": [{
            "finish_reason": "stop",  # local servers sometimes say "stop" despite tool calls
            "message": {"content": None, "tool_calls": [
                {"id": "x", "function": {"name": "add", "arguments": '{"a": 1}'}},
                {"id": "y", "function": {"name": "add", "arguments": '{"a": 1,'}},
            ]},
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    }
    r = from_openai_response(data, "m")
    assert r.stop_reason == "tool_use"
    assert r.content[0]["input"] == {"a": 1}
    assert "__invalid_arguments__" in r.content[1]["input"]
    assert r.usage.input_tokens == 10


def test_openai_provider_over_mock_http():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "hi"}}]})

    p = OpenAICompatProvider("m1", base_url="http://x/v1", api_key="k", client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = p.complete(system="s", messages=[user("hello")], tools=TOOLS)
    assert r.content == [{"type": "text", "text": "hi"}] and r.stop_reason == "end_turn"
    assert seen["url"] == "http://x/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"]["tools"][0]["function"]["name"] == "add"


def test_anthropic_provider_caching_and_retry(monkeypatch):
    monkeypatch.setattr("harness.providers.base.time.sleep", lambda s: None)
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(json.loads(req.content))
        if len(calls) == 1:
            return httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}})
        assert req.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(200, json={
            "content": [{"type": "tool_use", "id": "t", "name": "add", "input": {"a": 1}}],
            "stop_reason": "tool_use", "model": "claude-haiku-5-5",
            "usage": {"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 100},
        })

    p = AnthropicProvider("claude-haiku-5-5", api_key="k", client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = p.complete(system="sys", messages=[user("hi")], tools=TOOLS)
    assert len(calls) == 2  # retried after 529 overloaded
    body = calls[1]
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert body["messages"][-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert r.stop_reason == "tool_use" and r.usage.cache_read_tokens == 100


def test_anthropic_non_retryable_error():
    p = AnthropicProvider("m", api_key="bad", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="invalid x-api-key"))))
    with pytest.raises(ProviderError) as e:
        p.complete(system="", messages=[user("hi")], tools=[])
    assert e.value.status == 401 and not e.value.retryable


@pytest.mark.parametrize(
    "reply,kind",
    [
        ('{"tool_calls": [{"name": "add", "input": {"a": 1}}]}', "tool_use"),
        ('```json\n{"tool_calls": [{"name": "add", "input": {"a": 1}}]}\n```', "tool_use"),
        ('Sure! {"tool_calls": [{"name": "add", "input": {"a": "}"}}]} hope that helps', "tool_use"),
        ('{"final": "The answer is 4."}', "text"),
        ("no json here", "text"),
    ],
)
def test_prompted_parse_reply(reply, kind):
    blocks = parse_reply(reply)
    assert blocks[0]["type"] == kind


def test_render_transcript_round_trip():
    t = render_transcript([user("q"), {"role": "assistant", "content": [tool_use("add", {"a": 1}, id="i")]},
                           {"role": "user", "content": [tool_result("i", "2", True)]}])
    assert "<user>" in t and '"tool_calls"' in t and 'error="true"' in t


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX shebang script as a fake `claude`")
def test_claude_cli_provider_with_fake_binary(tmp_path, monkeypatch):
    log = tmp_path / "log.json"
    fake = tmp_path / "claude"
    fake.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, os, sys
        prompt = sys.stdin.read()
        json.dump({{"argv": sys.argv[1:], "has_key": "ANTHROPIC_API_KEY" in os.environ, "cwd": os.getcwd(), "prompt": prompt}}, open({str(log)!r}, "w"))
        print(json.dumps({{"type": "result", "subtype": "success", "is_error": False,
            "result": '{{"tool_calls": [{{"name": "add", "input": {{"a": 3}}}}]}}',
            "usage": {{"input_tokens": 50, "output_tokens": 9}}, "total_cost_usd": 0.001}}))
    """))
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    p = ClaudeCLIProvider("sonnet", claude_bin=str(fake))
    r = p.complete(system="You add numbers.", messages=[user("add 3")], tools=TOOLS)
    assert r.content[0]["type"] == "tool_use" and r.content[0]["input"] == {"a": 3}
    rec = json.loads(log.read_text())
    assert rec["has_key"] is False  # subscription login is used, not the API key
    argv = rec["argv"]
    assert argv[argv.index("--tools") + 1] == "" and "--system-prompt" in argv
    assert "Tool protocol" in argv[argv.index("--system-prompt") + 1]
    assert os.path.realpath(rec["cwd"]) != os.path.realpath(os.getcwd())  # isolated temp dir
    assert "<user>" in rec["prompt"]


def test_fallback_moves_on_only_for_retryable_errors():
    class Broken:
        name, model = "broken", "x"

        def __init__(self, retryable):
            self.retryable = retryable

        def complete(self, **kw):
            raise ProviderError("rate limited", retryable=self.retryable)

    fb = FallbackProvider([Broken(True), FakeProvider([say("from backup")])])
    assert fb.complete(system="", messages=[user("hi")], tools=[]).content[0]["text"] == "from backup"
    with pytest.raises(ProviderError):
        FallbackProvider([Broken(False), FakeProvider([say("x")])]).complete(system="", messages=[user("hi")], tools=[])


def test_fallback_skips_unconfigured_providers(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    fb = FallbackProvider([get_provider("gemini:gemini-3.8-flash"), get_provider("anthropic:claude-haiku-5-5"), FakeProvider([say("local ok")])])
    r = fb.complete(system="", messages=[user("hi")], tools=[])
    assert r.content[0]["text"] == "local ok"


def test_missing_claude_binary_is_retryable():
    p = ClaudeCLIProvider("sonnet", claude_bin="/definitely/not/here/claude")
    with pytest.raises(ProviderError) as e:
        p.complete(system="", messages=[user("hi")], tools=[])
    assert e.value.retryable
