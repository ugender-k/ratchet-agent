# Decisions

One line each: what was chosen, and why.

## Orchestration
- **LangGraph, not a hand-rolled loop.** Resumable, checkpointed execution was a hard requirement; the library gives interrupts, a checkpointer API and graph introspection instead of me re-implementing them.
- **SQLite checkpointer** (`langgraph-checkpoint-sqlite`). Zero-ops for a CLI. Postgres (`langgraph-checkpoint-postgres`) is the upgrade path when several workers need to share state; the graph code doesn't change, only the saver passed to `build_graph`.
- **Two roles: planner and coder.** The planner (no tools) writes a short plan once; the coder picks one tool call per turn. Separating them keeps the planning prompt free of tool schemas and makes the plan inspectable in state. One tool call per turn keeps every step a single checkpoint.
- **Routing is `code → gate → act → observe → decide`.** `gate` is its own node so permission checks and human approval happen before any effect and show up as a distinct step in the graph and in traces.
- **The harness verifies "done".** When the model stops calling tools, a `verify` node re-runs the tests. Red tests send the model back (twice) instead of ending the run; a model's claim of success is never trusted.
- **Limits live inside the graph** (`decide` node): steps, active wall-clock seconds, cumulative tokens. On breach the run ends `stopped` with the diff so far; it can be resumed with higher limits. Wall-clock counts time spent in nodes, not time a paused task sat waiting for a human.
- **State is a typed dict** with explicit fields (goal, plan, messages, step/token/cost counters, diffs, test result, status). Nothing important lives in globals; the toolbox's read-before-edit memory is rebuilt from `read_files` in state after a resume.

## Safety and permissions
- **Human-in-the-loop via `interrupt()`.** Writes (shown as a diff), commits, and shell commands outside the allowlist pause the graph; the pause is checkpointed, so the process can exit and the answer can arrive later (`ratchet resume --approve`).
- **`--auto-approve` takes action types, never "all".** Allowed values: `write`, `commit`, `shell`. Anything else is a hard error. Commands the policy denies never reach a human at all.
- **Three-way shell policy: allow / ask / deny.** Allowlisted commands run; destructive-but-legitimate ones (`git push`, `rm file`, unknown programs) ask; recursive deletes, force flags, pipes to shells, network tools, privilege escalation and paths outside the repo are denied outright. Commands run without a shell, with a stripped environment (no secrets), cwd pinned to the repo and a timeout.
- **Permission scopes (`read`, `write`, `exec`) are enforced twice**: in the graph's gate (a read-only task cannot write even if the model asks) and again in the MCP server, so a different client can't bypass them.
- **Typed errors, not tracebacks.** Every tool returns `{ok, output, error: {error_code, message, retryable}}`. The orchestrator uses `retryable` to retry once; the model sees a compact `ERROR[CODE]` line.

- **Tests and pytest config are read-only to the agent** (`--allow-test-edits` lifts it). They define "passing", so an agent that can rewrite them can fake success. `pyproject.toml` and `setup.cfg` count as pytest config, so dependency changes need the flag too.
- **The hosted demo runs only its own sample with a fixed task.** `run_tests` executes repository code as the same user as the handler, which can read the provider keys from `/proc`; no caller input reaches that code.
- **`git_commit` takes only files the task changed**, so your uncommitted work and untracked secrets stay out.

## Idempotency
- **Key = sha256(task id, tool, args, epoch)**, where epoch is the number of tool calls already completed. The window being closed is "the tool ran, the process died before the checkpoint was saved": on replay the same key hits the log and the cached result is returned instead of re-running (which would fail or double-apply).
- **Epoch is in the key** so a repeated call (edit A→B, revert, edit A→B again) is not mistaken for a replay. It counts completed calls, not only mutations: a failed call leaves its intent behind, and repeating it must run it again instead of looking like crash recovery.
- **Checkpoints are written synchronously** (`durability="sync"`). LangGraph's default saves in the background while the next node runs, so a kill could leave an edit on disk that the checkpoint knew nothing about.
- **Only successes are logged.** Failed calls must stay free to retry.

- **Intent is recorded before a mutating tool runs** (the hash of the file it should produce, or HEAD before a commit). That closes the window between the effect and the log write. An interrupted shell command cannot be verified, so it is reported as `INTERRUPTED` and not repeated.
- **Mutating tools are never auto-retried.** A command that timed out may already have acted.
- **`undo` restores from originals saved in the checkpoint**, taken in `gate` so they are durable before `act` writes. It skips files changed since, and does not reverse commits or shell side effects.

## Tools and MCP
- **One tool registry** feeds the LLM function schemas, the scopes and the MCP server, so the contract can't drift between them.
- **MCP server on the low-level SDK API** (not FastMCP) because tool schemas, the shared output schema and per-tool scope metadata are generated from the registry. Scope is exposed in `_meta.scope` and via annotations.
- **`approved` is an extra MCP argument on `run_shell` only**, not part of the model-facing spec; it is set by the human-approval layer. Documented as a trust boundary: a client that can set it is already trusted.
- **Tools run in-process by default** (Lambda, tests, speed); `--via-mcp` routes the same calls through the stdio MCP server.
- **Edits are search/replace blocks that must match exactly once.** Unified diffs break on wrong context; whole-file rewrites are costly and can silently drop code. Ambiguity is returned to the model as `EDIT_NO_MATCH` / `EDIT_AMBIGUOUS` with line numbers, never guessed.
- **Read-before-edit**, did-you-mean paths, and appending the source modules imported by a failing test to `run_tests` output: each was added after a real failure trace of a small model editing from imagination.
- **tree-sitter repo map**, ranked by cross-file references and filled to a token budget, so context cost is constant in repo size.

## Models
- **LiteLLM as the only provider layer.** Local Ollama is the default for development (no cost, no network); Groq is a config profile for the hosted demo; Anthropic and OpenAI are profiles too. Switching is `--model` or `RATCHET_MODEL`, not a code change.
- **Fallback parser for tool calls emitted as JSON text**, which small local models do instead of structured calls.

- **Ollama gets an explicit 16k window (`num_ctx`).** Its default on this machine was 4096, which silently truncated prompts. Fixing it removed truncation but did not raise the pass rate.
- **Transient provider errors are retried with backoff** (2, 8, 30 s); the hosted demo sets retries to 0 because of its 29 s ceiling.
- **One tool call per turn, also in history.** A second call in one reply is dropped, since an unanswered call makes providers reject the conversation.
- **No-op edits are errors.** Two other loop fixes (reverting edits that do not improve the tests; raising temperature when stuck) were measured, moved the pass rate within run-to-run noise, and were not kept.

## Sandbox
- **Opt-in, and only the two tools that execute repository code** (`run_tests`, `run_shell`) go into the container. Read, write and git tools stay on the host, so the agent's approvals, idempotency log and diffs behave the same in both modes.
- **One fresh container per command** (`--rm`, no network, no capabilities, caller's uid). Slower than a long-lived one, and there is no state to clean up or leak between steps; a timed-out container is removed explicitly, because killing the docker client does not stop it.
- **`.git` is read-only inside, hooks are off outside.** Host-side git obeys `.git/config` and hooks, so contained code must not be able to write them, and hooks that run files from the work tree must not run. This is also why the repository root has to own a `.git`.
- **Links are never followed out of the repository**, on the host or into mounts. Code in the container can create a link to any path; following it later would hand the target to the model or to the next container.
- **Never falls back to the host.** A missing image or a dead daemon is an error, not a reason to run unsandboxed.

## Real repositories
- **The project's `.venv`/`venv` is used for tests and approved shell commands only.** Read tools never put it on `PATH`, so a read-only task cannot execute a binary that lives in the repository.
- **The test command and its timeout are flags** (`--test-cmd`, `--test-timeout`), stored with the task so `resume` reuses them.

## Testing
- **A scripted stand-in model** drives the graph deterministically for unit and integration tests, so CI needs no model.
- **Non-determinism test:** a randomized stand-in solves the same task in different valid orders; assertions are structural (tests green, only the expected file changed, step count bounded), plus a check that the trajectories really differ. A `live` variant does the same with a real local model.
- **Eval harness:** 25 bug-injection tasks over five small repos; pass means the repo's own tests pass on an independent re-run and no test file was edited.

## Packaging and deployment
- **Multi-stage, architecture-aware Dockerfile.** The builder detects `uname -m` and fetches the matching ripgrep binary, so one file builds on Apple Silicon and x86_64. Two final targets: `cli` and `lambda`.
- **Lambda container image behind API Gateway.** Scales to zero natively; no idle instance to start or stop.
- **REST API (v1) rather than an HTTP API.** Usage plans, quotas and API keys exist only on REST APIs, and they are the abuse guard. Consequence: a 29-second integration ceiling, so the hosted demo caps a run at 10 steps / 20 s.
- **Guards:** API key required, 1 req/s throttle with burst 2, 300 requests/month quota, a per-request token budget, and a $1 monthly AWS Budget alert.
- **Groq key as a Lambda environment variable**, passed from a GitHub Actions secret. Secrets Manager isn't free at rest and an env var is adequate for a demo of this size.
- **GitHub OIDC role instead of stored AWS keys.** CI assumes a role scoped to this repo's `main` branch with only the ECR/Lambda actions it needs.
- **CD updates function code to a digest-pinned image, smoke-tests, and rolls back** to the previous image if the smoke test fails.
- **Two provider keys, one model.** Rate limits are per provider account, so `RATCHET_API_KEYS="k1,k2"` alternates calls between keys from separate accounts and retries a rate-limited call once on the other key. It raises the token-per-minute ceiling for a single run; it does not raise the monthly or per-account quota.
