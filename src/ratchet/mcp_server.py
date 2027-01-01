"""MCP server (stdio) exposing the agent's tools. Each tool advertises an input schema, the shared output schema, and a
permission scope in `_meta.scope` (also reflected in annotations). Scopes are enforced here too, not only in the orchestrator.
Errors are typed `{error_code, message, retryable}` objects in the structured result; the server never leaks a traceback."""
import anyio
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .tools import OUTPUT_SCHEMA, TOOL_DEFS
from .tools.toolbox import TEST_TIMEOUT, Toolbox, ToolResult


def make_server(repo, scopes: set[str], allow_test_edits: bool = False, test_cmd: str | None = None,
                test_timeout: float = TEST_TIMEOUT, sandbox_image: str | None = None) -> Server:
    tb = Toolbox(repo, allow_test_edits, test_cmd, test_timeout, sandbox_image)
    server = Server("ratchet-tools")

    def tool_schema(t) -> dict:
        s = t.input_schema()
        if t.name == "run_shell":  # set only by a human-approval layer; not part of the model-facing spec
            s["properties"]["approved"] = {"type": "boolean", "description": "Human approval for off-allowlist commands"}
        return s

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [types.Tool(name=t.name, description=f"[{t.scope}] {t.description}", inputSchema=tool_schema(t),
                           outputSchema=OUTPUT_SCHEMA, _meta={"scope": t.scope},
                           annotations=types.ToolAnnotations(readOnlyHint=t.scope == "read", destructiveHint=t.scope != "read"))
                for t in TOOL_DEFS.values() if t.scope in scopes]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> dict:
        t = TOOL_DEFS.get(name)
        if t is None:
            return ToolResult.fail("UNKNOWN_TOOL", f"unknown tool {name!r}").to_dict()
        if t.scope not in scopes:
            return ToolResult.fail("PERMISSION_DENIED", f"tool {name!r} needs scope {t.scope!r}; server grants {sorted(scopes)}").to_dict()
        args = dict(arguments or {})
        approved = bool(args.pop("approved", False)) if name == "run_shell" else False
        return await anyio.to_thread.run_sync(lambda: tb.call(name, args, approved).to_dict())

    return server


def serve(repo, scopes: set[str], allow_test_edits: bool = False, test_cmd: str | None = None,
          test_timeout: float = TEST_TIMEOUT, sandbox_image: str | None = None) -> None:
    server = make_server(repo, scopes, allow_test_edits, test_cmd, test_timeout, sandbox_image)

    async def main() -> None:
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())

    anyio.run(main)
