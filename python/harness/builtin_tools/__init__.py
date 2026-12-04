"""Ready-made tool sets. Each factory returns plain Tool objects you can mix freely."""

from .files import Workspace, make_file_tools
from .memory import make_memory_tools
from .shell import make_shell_tool
from .web import make_web_tools

__all__ = ["Workspace", "make_file_tools", "make_memory_tools", "make_shell_tool", "make_web_tools"]
# Browser tools live in .browser and import Playwright lazily:
#   from harness.builtin_tools.browser import BrowserSession, make_browser_tools
