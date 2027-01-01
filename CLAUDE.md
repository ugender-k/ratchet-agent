# CLAUDE.md

Context for working on **ratchet**: a checkpointed, resumable CLI coding agent. LangGraph orchestrates it, tools are exposed over MCP,
and any model works through LiteLLM (local Ollama by default, Groq for the hosted demo).

## Layout
```
src/ratchet/
  graph.py          LangGraph state graph: plan -> code -> gate -> act -> observe -> decide (+ verify, finish). Limits, HITL, idempotency live here.
  runner.py         Runtime: SQLite checkpointer + idempotency log, start/resume/stream, interrupt handling. CLI, evals and Lambda all use it.
  tools/__init__.py Tool registry (name, scope, schema, mutating). Single source for LLM specs, scopes and the MCP server.
  tools/toolbox.py  Tool implementations; every tool returns a typed ToolResult, never raises to the caller.
  safety.py         run_shell policy: classify() -> allow | ask | deny. Pure functions.
  sandbox.py        --sandbox docker: the `docker run` command for run_tests/run_shell.
  idempotency.py    SQLite log of successful mutating calls, keyed by sha256(task, tool, args, epoch), plus intents for crash recovery.
  mcp_server.py / mcp_client.py   MCP server (stdio) and a sync client the graph can use (--via-mcp).
  llm.py, config.py, default.toml LiteLLM wrapper, model profiles (local, groq, anthropic, openai).
  repomap.py        tree-sitter symbol map, token-bounded.
  lambda_handler.py Hosted-demo entrypoint (API Gateway REST -> Lambda).
tests/              unit + integration (scripted stand-in model), fixtures/sample_repo is the checked-in project with known bugs.
evals/              20 bug-injection tasks over 4 toy repos; `python evals/run.py --model local`.
infra/              SAM template (demo stack) and bootstrap.yaml (ECR + GitHub OIDC role).
```

## Commands
```bash
pip install -e '.[dev]'
ruff check src tests evals && mypy src
pytest -m "not live"            # offline; no model needed
pytest -m live                  # needs Ollama running with qwen2.5-coder:7b
ratchet run "the tests fail, fix the bug" --repo . --auto-approve write
ratchet resume <task-id> [--approve|--reject] [--max-steps N]
```

## Conventions
- Model-supplied paths go through `Toolbox.resolve` only; never join them onto the root elsewhere.
- Test files and pytest config are protected (`TEST_PROTECTED`); read tools must never execute anything from the repo.
- Only `Toolbox._run(..., project=True)` executes repository code; that is the one place the sandbox applies. Anything new that runs repo code goes through it.
- A tool never raises: return `ToolResult.fail(code, message, retryable)`. Add new error codes to the docstring of the tool that emits them.
- Anything with an effect on disk, git, or the shell is `mutating=True` in the registry (so it goes through the idempotency log) and, if destructive, needs an approval class in `graph.gate`.
- `--auto-approve` accepts only the action types in `APPROVAL_CLASSES`; never add an "all".
- Limits are enforced inside the graph (`decide`), not in the CLI.
- Tests use `ScriptedLLM` (tests/conftest.py); don't make the offline suite depend on a model. Assert structure, not transcripts, wherever a real model is involved.
- Conventional Commits (`feat(scope): ...`). No generated files, session databases, or secrets in git.

## Adding a tool
1. Add a `ToolDef` to `TOOL_DEFS` in `tools/__init__.py` (name, scope `read|write|exec`, description, params, `mutating`).
2. Implement a method with the same name on `Toolbox` returning `ToolResult`.
3. If it needs human approval, classify it in `graph.gate`.
4. Add unit tests in `tests/test_tools.py`; the MCP server and LLM specs pick it up automatically.
