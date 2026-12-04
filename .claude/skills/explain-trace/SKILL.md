---
name: explain-trace
description: Reads the most recent harness run trace (python/runs/*.jsonl) and explains what the agent did, where it went wrong and what to change. Use when the user asks why an agent run failed, looped, or cost too much.
disable-model-invocation: true
---

## Latest trace files
!`ls -t python/runs/*.jsonl 2>/dev/null | head -3`

## Instructions
1. Read the newest trace above (it is JSON lines: run_start, model_response, tool_call, tool_result, run_end).
2. Reconstruct the run as a short numbered timeline: what the model tried, which tools it called, which failed and why.
3. Diagnose the root cause. Common ones: vague tool descriptions, tool errors that weren't actionable, huge tool outputs, a loop on the same failing call, the task being under-specified, a model too small for the job.
4. Recommend the smallest change that would fix it (a tool description, a system prompt line, a limit, a different model tier) and explain why.
