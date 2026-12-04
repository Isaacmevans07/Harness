---
name: new-tool
description: Adds a new tool to the Python harness (python/harness) the right way - function, schema, safety flags, test. Use when the user asks to add, create or expose a new tool or capability to the course agent.
---

# Adding a tool to the course harness

Follow these steps in order. Each one exists because skipping it causes a specific, common agent bug.

1. **Write the function** in the right module under `python/harness/builtin_tools/` (or a new module).
   - Type-hint every parameter; the schema is generated from the hints (`harness/tools.py`).
   - Write a Google-style docstring: first line says *what it does and when to use it*; an `Args:` section describes each parameter. The model only sees this text, never the code.
   - Return a string (or something JSON-serialisable). Raise exceptions for failures; the registry turns them into error results the model can react to.

2. **Choose the safety flags** on `@tool(...)`:
   - `requires_approval=True` for anything that writes, deletes, spends money, sends messages, or touches accounts.
   - `parallel_safe=True` only for read-only tools with no shared state.
   - `max_output_chars` if the tool can return large text.

3. **Guard the inputs**: paths through `Workspace.resolve`, URLs through the allow-list, never pass secrets into the result.

4. **Test it** in `python/tests/` with `FakeProvider`: script a `call("your_tool", {...})` then `say("...")`, and assert on what the tool returned in `fake.requests[1]`. Add one test for the error path.

5. Run `cd python && uv run pytest -q` and make sure everything passes.

6. Tell the user which chapter of the course this relates to (tools: chapter 05; safety: chapter 13).
