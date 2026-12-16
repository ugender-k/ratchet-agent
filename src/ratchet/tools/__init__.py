"""Tool definitions: one registry feeds the LLM function schemas, the permission scopes and the MCP server."""
from dataclasses import dataclass, field

READ, WRITE, EXEC = "read", "write", "exec"


@dataclass(frozen=True)
class ToolDef:
    name: str
    scope: str  # read | write | exec
    description: str
    params: dict = field(default_factory=dict)  # name -> description (all strings)
    mutating: bool = False  # mutating tools go through the idempotency log

    def input_schema(self) -> dict:
        return {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in self.params.items()},
                "required": list(self.params), "additionalProperties": False}

    def llm_spec(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                  "parameters": self.input_schema()}}


TOOL_DEFS = {t.name: t for t in [
    ToolDef("read_file", READ, "Read a file in the repo.", {"path": "Path relative to repo root"}),
    ToolDef("list_files", READ, "List files under a directory (recursive, skips .git).", {"path": "Directory, '.' for root"}),
    ToolDef("search", READ, "ripgrep the repo for a regex pattern.", {"pattern": "Regex pattern"}),
    ToolDef("git_status", READ, "Show git status (short)."),
    ToolDef("git_diff", READ, "Show uncommitted changes."),
    ToolDef("write_file", WRITE, "Create or overwrite a file. Overwriting requires reading it first.",
            {"path": "Path relative to repo root", "content": "Full file content"}, mutating=True),
    ToolDef("edit_file", WRITE, "Replace `search` with `replace` in a file. Fails unless `search` matches exactly once.",
            {"path": "Path relative to repo root", "search": "Exact text to find (must be unique)", "replace": "Replacement text"},
            mutating=True),
    ToolDef("git_commit", WRITE, "Commit all current changes.", {"message": "Commit message"}, mutating=True),
    ToolDef("run_tests", EXEC, "Run the repo's pytest suite. On failure also returns the source modules the failing tests import."),
    ToolDef("run_shell", EXEC, "Run a shell command in the repo root (no pipes/redirects). Allowlisted commands run directly; "
            "others need human approval.", {"cmd": "Command line"}, mutating=True),
]}

# Output contract shared by every tool (and advertised by the MCP server).
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "output": {"type": "string"},
        "error": {"type": ["object", "null"], "properties": {
            "error_code": {"type": "string"}, "message": {"type": "string"}, "retryable": {"type": "boolean"}}},
    },
    "required": ["ok", "output", "error"],
}
