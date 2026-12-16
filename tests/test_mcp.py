from conftest import FULL_FIX, ScriptedLLM
from ratchet.graph import Limits
from ratchet.mcp_client import McpToolClient
from ratchet.runner import Runtime
from ratchet.tools import OUTPUT_SCHEMA, TOOL_DEFS


def test_server_lists_tools_with_schemas_and_scopes(repo):
    c = McpToolClient(repo)
    try:
        assert set(c.tools) == set(TOOL_DEFS)
        t = c.tools["edit_file"]
        assert t.inputSchema["required"] == ["path", "search", "replace"]
        assert t.outputSchema == OUTPUT_SCHEMA and t.meta["scope"] == "write"
        assert c.tools["read_file"].annotations.readOnlyHint is True and c.tools["run_shell"].meta["scope"] == "exec"
    finally:
        c.close()


def test_server_enforces_scopes_itself(repo):
    c = McpToolClient(repo, scopes="read")  # a read-only server never lists or runs write/exec tools
    try:
        assert {t.meta["scope"] for t in c.tools.values()} == {"read"}
        r = c.call("edit_file", {"path": "shop.py", "search": "a", "replace": "b"})
        assert not r.ok and r.error_code == "PERMISSION_DENIED" and not r.retryable
        assert c.call("read_file", {"path": "shop.py"}).ok
    finally:
        c.close()


def test_typed_errors_cross_the_protocol(repo):
    c = McpToolClient(repo)
    try:
        r = c.call("read_file", {"path": "nope.py"})
        assert (r.ok, r.error_code, r.retryable) == (False, "NOT_FOUND", False)
        assert c.call("run_shell", {"cmd": "rm -rf ."}).error_code == "POLICY_DENIED"
        assert c.call("run_shell", {"cmd": "git push origin main"}).error_code == "APPROVAL_REQUIRED"
        assert c.call("run_shell", {"cmd": "echo hi"}, approved=True).ok
        assert c.call("nope", {}).error_code == "UNKNOWN_TOOL"
    finally:
        c.close()


def test_full_graph_run_through_mcp(repo, home):
    holder = {}

    def factory(tb):
        holder["c"] = McpToolClient(tb.root)
        return holder["c"].call

    rt = Runtime(ScriptedLLM(FULL_FIX), repo, Limits(), db_dir=home, call_tool_factory=factory)
    try:
        out = rt.start("fix", auto_approve=["write"])
        assert out.ok and len(out.state["diffs"]) == 2
    finally:
        holder["c"].close()
