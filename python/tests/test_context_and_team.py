from harness import Agent, ToolRegistry, tool
from harness.context import CLEARED, ContextManager
from harness.messages import has_tool_results, tool_result, tool_use, user
from harness.multi_agent import ORCHESTRATOR_SYSTEM, Specialist, Team
from harness.providers.base import ModelResponse, Usage
from harness.providers.fake import FakeProvider, call, say
from harness.agent import AgentConfig


def long_history(n_turns: int):
    msgs = [user("Find the cheapest flight.")]
    for i in range(n_turns):
        msgs.append({"role": "assistant", "content": [tool_use("search", {"q": i}, id=f"t{i}")]})
        msgs.append({"role": "user", "content": [tool_result(f"t{i}", "x" * 1000)]})
    return msgs


def test_clear_old_tool_results_keeps_recent():
    cm = ContextManager(keep_recent_tool_results=2)
    out = cm.clear_old_tool_results(long_history(5))
    results = [b["content"] for m in out for b in m["content"] if b["type"] == "tool_result"]
    assert results[:3] == [CLEARED] * 3 and results[3:] == ["x" * 1000] * 2


def test_compaction_produces_valid_history():
    summarizer = FakeProvider([say("SUMMARY: searched 10 routes, cheapest so far QF9.")])
    cm = ContextManager(keep_recent_messages=4)
    out = cm.compact(long_history(10), summarizer)
    assert cm.compactions == 1
    assert out[0]["role"] == "user" and "Find the cheapest flight." in out[0]["content"][0]["text"]
    assert "SUMMARY" in out[0]["content"][0]["text"]
    assert out[1]["role"] == "assistant"  # tail starts at an assistant turn
    # alternation and tool pairing are intact
    for a, b in zip(out, out[1:]):
        assert a["role"] != b["role"]
    ids_used = {b["id"] for m in out for b in m["content"] if b["type"] == "tool_use"}
    ids_answered = {b["tool_use_id"] for m in out for b in m["content"] if b["type"] == "tool_result"}
    assert ids_answered <= ids_used


def test_agent_compacts_when_over_budget():
    # tiny window forces compaction on turn 3
    script = [call("echo", {"s": "a" * 3000}), call("echo", {"s": "b" * 3000}), call("echo", {"s": "c"}), say("done")]
    worker = FakeProvider(script)
    summarizer = FakeProvider([say("summary") for _ in range(5)])

    @tool
    def echo(s: str) -> str:
        """Echo."""
        return s

    cm = ContextManager(max_context_tokens=2000, compact_at=0.5, keep_recent_messages=2, summary_provider=summarizer)
    r = Agent(worker, ToolRegistry().add(echo), context=cm).run("task")
    assert r.stop == "done" and cm.compactions >= 1
    assert not has_tool_results(worker.requests[-1]["messages"][0])


def test_team_delegation_parallel_and_shared_budget():
    priced = Usage(input_tokens=100_000, output_tokens=0)  # $0.20 on sonnet-5-5
    def spec(name, answer):
        return Specialist(
            name=name,
            description=f"{name} specialist",
            system=f"You are {name}.",
            provider=FakeProvider([ModelResponse([{"type": "text", "text": answer}], "end_turn", priced, "claude-sonnet-5-5")]),
        )

    team = Team([spec("north", "North: 3 listings"), spec("south", "South: 5 listings")], worker_provider=FakeProvider())
    orchestrator = FakeProvider([
        call("delegate_parallel", {"tasks": [{"agent": "north", "task": "search north"}, {"agent": "south", "task": "search south"}]}),
        say("8 listings total"),
    ])
    agent = Agent(orchestrator, ToolRegistry().add(*team.tools()), AgentConfig(system=ORCHESTRATOR_SYSTEM), meter=team.meter)
    r = agent.run("find houses")
    report = orchestrator.requests[1]["messages"][2]["content"][0]["content"]
    assert "North: 3 listings" in report and "South: 5 listings" in report
    assert r.text == "8 listings total"
    assert abs(team.meter.usd - 0.40) < 1e-9  # both workers billed to the shared meter
    schema = orchestrator.requests[0]["tools"][0]["input_schema"]
    assert schema["properties"]["agent"]["enum"] == ["north", "south"]


def test_unknown_specialist_is_reported():
    team = Team([], worker_provider=FakeProvider())
    assert "no specialist" in team.run_specialist("ghost", "x")
