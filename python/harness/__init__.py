"""harness: a small, readable AI agent harness for learning (chapters 03-09 of the course).

    from harness import Agent, AgentConfig, ToolRegistry, get_provider, tool
    from harness.builtin_tools import make_file_tools

    @tool
    def add(a: int, b: int) -> int:
        '''Add two integers.'''
        return a + b

    agent = Agent(get_provider("ollama:qwen3.5:9b"), ToolRegistry().add(add))
    print(agent.run("What is 2+40? Use the tool.").text)
"""

from .agent import Agent, AgentConfig, RunResult, allow_all, console_approver
from .context import ContextManager
from .messages import Message, ToolSpec
from .pricing import CostMeter
from .providers import get_provider
from .tools import Tool, ToolOutcome, ToolRegistry, tool
from .tracing import Tracer

__all__ = [
    "Agent",
    "AgentConfig",
    "ContextManager",
    "CostMeter",
    "Message",
    "RunResult",
    "Tool",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "Tracer",
    "allow_all",
    "console_approver",
    "get_provider",
    "tool",
]
