"""Synchronous MCP client for the orchestrator: one persistent stdio session to `ratchet mcp`, driven from a background loop."""
import asyncio
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .tools.toolbox import TEST_TIMEOUT, ToolResult


class McpToolClient:
    def __init__(self, repo, scopes: str = "read,write,exec", allow_test_edits: bool = False,
                 test_cmd: str | None = None, test_timeout: float = TEST_TIMEOUT,
                 sandbox_image: str | None = None):
        self._flags = ["--allow-test-edits"] if allow_test_edits else []
        self._flags += ["--test-timeout", str(test_timeout)] + (["--test-cmd", test_cmd] if test_cmd else [])
        self._flags += ["--sandbox", "docker", "--sandbox-image", sandbox_image] if sandbox_image else []
        self._call_timeout = test_timeout + 60  # room to remove a container that timed out
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._error: BaseException | None = None
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        self._main_task = asyncio.run_coroutine_threadsafe(self._main(str(repo), scopes), self._loop)
        if not self._ready.wait(timeout=30) or self._error:
            raise RuntimeError(f"could not start the MCP server: {self._error}")

    async def _main(self, repo: str, scopes: str) -> None:
        """Whole session lives in ONE task: anyio cancel scopes must be entered and exited by the same task."""
        self._stop = asyncio.Event()
        params = StdioServerParameters(command=sys.executable, args=["-P", "-m", "ratchet", "mcp", "--repo", repo, "--scopes", scopes, *self._flags])
        try:
            async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
                await session.initialize()
                self.session = session
                self.tools = {t.name: t for t in (await session.list_tools()).tools}
                self._ready.set()
                await self._stop.wait()
        except BaseException as e:  # surfaced to the constructor if startup failed
            self._error = e
            self._ready.set()

    def call(self, name: str, args: dict, approved: bool = False) -> ToolResult:
        payload = {**args, **({"approved": True} if approved and name == "run_shell" else {})}
        res = asyncio.run_coroutine_threadsafe(self.session.call_tool(name, payload), self._loop).result(timeout=self._call_timeout)
        if res.structuredContent is not None:
            return ToolResult.from_dict(res.structuredContent)
        return ToolResult.fail("TOOL_FAILED", "".join(getattr(c, "text", "") for c in res.content)[:300])

    def close(self) -> None:
        self._loop.call_soon_threadsafe(self._stop.set)
        try:
            self._main_task.result(timeout=10)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
