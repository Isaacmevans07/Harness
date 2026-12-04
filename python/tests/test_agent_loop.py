import time

from harness import Agent, AgentConfig, ToolRegistry, allow_all, tool
from harness.providers.base import ModelResponse, Usage
from harness.providers.fake import FakeProvider, call, calls, say


@tool(parallel_safe=True)
def get_weather(city: str) -> str:
    """Weather for a city."""
    return f"{city}: 24C, sunny"


@tool(requires_approval=True)
def delete_everything() -> str:
    """Dangerous."""
    return "deleted"


@tool(parallel_safe=True)
def slow(n: int) -> str:
    """Sleeps."""
    time.sleep(0.3)
    return str(n)


def test_plain_answer():
    agent = Agent(FakeProvider([say("Hello!")]))
    r = agent.run("hi")
    assert r.text == "Hello!" and r.stop == "done" and r.turns == 1


def test_tool_round_trip_and_message_structure():
    fake = FakeProvider([call("get_weather", {"city": "Adelaide"}, id="t1"), say("It's 24C in Adelaide.")])
    r = Agent(fake, ToolRegistry().add(get_weather)).run("weather?")
    assert r.text == "It's 24C in Adelaide." and r.turns == 2
    second = fake.requests[1]["messages"]
    # user -> assistant(tool_use) -> user(tool_result) : the shape every API requires
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    res = second[2]["content"][0]
    assert res["type"] == "tool_result" and res["tool_use_id"] == "t1" and "24C" in res["content"]
    # the tool spec the model saw was generated from the function
    assert fake.requests[0]["tools"][0]["name"] == "get_weather"


def test_tool_errors_go_back_to_model():
    fake = FakeProvider([call("no_such_tool", {}), say("ok")])
    Agent(fake, ToolRegistry().add(get_weather)).run("x")
    res = fake.requests[1]["messages"][2]["content"][0]
    assert res["is_error"] is True and "get_weather" in res["content"]


def test_approval_fails_closed_without_approver():
    fake = FakeProvider([call("delete_everything"), say("fine")])
    Agent(fake, ToolRegistry().add(delete_everything)).run("x")
    res = fake.requests[1]["messages"][2]["content"][0]
    assert res["is_error"] and "denied" in res["content"]


def test_approval_allows_when_approved():
    fake = FakeProvider([call("delete_everything"), say("done")])
    Agent(fake, ToolRegistry().add(delete_everything), approver=allow_all).run("x")
    assert fake.requests[1]["messages"][2]["content"][0]["content"] == "deleted"


def test_before_tool_hook_blocks():
    fake = FakeProvider([call("get_weather", {"city": "Sydney"}), say("ok")])
    hook = lambda name, args: "Sydney is off limits" if args.get("city") == "Sydney" else None  # noqa: E731
    Agent(fake, ToolRegistry().add(get_weather), before_tool=hook).run("x")
    res = fake.requests[1]["messages"][2]["content"][0]
    assert res["is_error"] and "off limits" in res["content"]


def test_max_turns_stops_infinite_loops():
    fake = FakeProvider([call("get_weather", {"city": "X"}) for _ in range(10)])
    r = Agent(fake, ToolRegistry().add(get_weather), AgentConfig(max_turns=3)).run("x")
    assert r.stop == "max_turns" and r.turns == 3 and len(fake.requests) == 3


def test_budget_stops_spending():
    expensive = ModelResponse(
        [{"type": "tool_use", "id": "a", "name": "get_weather", "input": {"city": "X"}}],
        "tool_use",
        Usage(input_tokens=1_000_000, output_tokens=0),
        "claude-sonnet-5-5",  # $2 per million input tokens
    )
    fake = FakeProvider([expensive, expensive, say("never reached")])
    r = Agent(fake, ToolRegistry().add(get_weather), AgentConfig(max_cost_usd=1.0)).run("x")
    assert r.stop == "budget" and len(fake.requests) == 1 and r.cost_usd == 2.0
    # transcript stays valid: the unexecuted call still got a (error) result
    assert r.messages[-1]["content"][0]["type"] == "tool_result"


def test_parallel_safe_tools_run_concurrently():
    fake = FakeProvider([calls(("slow", {"n": 1}), ("slow", {"n": 2}), ("slow", {"n": 3})), say("done")])
    t0 = time.perf_counter()
    Agent(fake, ToolRegistry().add(slow)).run("x")
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.75, elapsed  # 3 x 0.3s sequential would be 0.9s
    results = fake.requests[1]["messages"][2]["content"]
    assert [r["content"] for r in results] == ["1", "2", "3"]  # order preserved


def test_history_continues_conversation():
    fake = FakeProvider([say("first"), say("second")])
    agent = Agent(fake)
    r1 = agent.run("one")
    agent.run("two", r1.messages)
    assert [m["role"] for m in fake.requests[1]["messages"]] == ["user", "assistant", "user"]
