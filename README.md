# ratchet

[![ci](https://github.com/ugender-k/ratchet-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ugender-k/ratchet-agent/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![M8ven Score](https://m8ven.ai/badge/mcp/ugender-k-ratchet-agent-dhh2yw?v=d4ed1db6be5abfb1ea15695ba212ae95)](https://m8ven.ai/mcp/ugender-k-ratchet-agent-dhh2yw?s=readme)

A checkpointed, resumable CLI coding agent. Give it a task; it reads and edits code, runs your tests, and keeps going until they
pass. If the process dies mid-task, `ratchet resume` continues from the last checkpoint instead of starting over.

**Showcase page with recorded demos and measurements:** https://ugender-k.github.io/ratchet-agent/

- **LangGraph** orchestration: `plan -> code -> gate -> act -> observe -> decide`, state checkpointed to SQLite after every node.
- **Hard limits inside the graph**: max steps, active wall-clock time, token budget. A breach ends the run gracefully with the partial diff.
- **Idempotent tool calls**: a replay after a crash returns the logged result instead of re-executing the edit, and an edit that
  landed but was never logged is recognised from the file's contents.
- **Human-in-the-loop** for writes, commits and off-allowlist shell commands; non-interactive runs pre-approve named action types only.
- **Tests are read-only to the agent**, and `git_commit` takes only the files the task changed.
- **Optional Docker sandbox**: run tests and shell commands in a container with no network and none of your environment.
- **`show` and `undo`**: see every tool call a task made, and restore the files it wrote.
- **Tools over MCP** with JSON schemas, read/write/exec permission scopes and typed error objects.
- **Any model** through LiteLLM: local Ollama for development, Groq for the hosted demo, Anthropic/OpenAI by config.
- **The harness never trusts "done"**: it re-runs the tests itself before reporting success.

```
 ratchet run "the tests fail, fix the bugs"
   plan   1. run the tests  2. read the failing module  3. fix it
   step 1 run_tests          step 2 edit_file  -> approval needed: diff shown, y/n
   step 3 run_tests          step 4 edit_file  -> approval needed
   step 5 run_tests          step 6 model finished   verify: tests pass
```

## Quickstart

```bash
pip install .                          # Python 3.11+
ollama pull qwen2.5-coder:7b           # local default, no API key; or export GROQ_API_KEY=... and use --model groq

cd path/to/your/git/repo               # needs a pytest suite
ratchet run "the tests fail, fix the bug"
```

| Command | What it does |
|---|---|
| `ratchet run "<task>" [--repo PATH] [--model local\|groq\|anthropic\|openai\|<litellm id>]` | Run a task. Each write shows a diff and asks for approval. |
| `... --auto-approve write,commit` | Pre-approve those action types (`write`, `commit`, `shell`); there is no "all". |
| `... --read-only` | Grant only the `read` scope (review tasks); no repository code is run. |
| `... --allow-test-edits` | Let the agent write test files and pytest config, including `pyproject.toml` and `setup.cfg` (blocked by default). |
| `... --max-steps N --max-seconds S --max-tokens T` | Graph-enforced limits (defaults 25 / 300 / 200000). |
| `... --sandbox docker [--sandbox-image IMG]` | Run tests and shell commands in a container (see [Sandbox](#sandbox)). |
| `... --via-mcp` | Route tool calls through the MCP server over stdio. |
| `ratchet resume <task-id> [--approve\|--reject]` | Continue after a crash, a pending approval, or a limit stop (raise the limit). |
| `ratchet tasks` | List recorded tasks. |
| `ratchet show <task-id>` | Every tool call, its outcome and the final diff. |
| `ratchet undo <task-id> [--force]` | Restore the files the task wrote (not commits or shell side effects). |
| `... --test-cmd "..." --test-timeout S` | How to run the tests, and how long one run may take (default 120 s). |
| `ratchet mcp --repo PATH --scopes read,write,exec` | Run the MCP tool server. |

Exit code 0 means the task finished **and** the tests pass. Checkpoints live in `~/.ratchet` (`RATCHET_HOME`). Model profiles:
`src/ratchet/default.toml` (copy to `./ratchet.toml` to change).

Docker: `docker compose run --rm ratchet run "the tests fail, fix the bug" --repo /repo` (mount a repo with `REPO=/path`; talks to Ollama on the host).

## Sandbox

By default tests run on your machine with your privileges. `--sandbox docker` runs `run_tests` and `run_shell` in a
throwaway container instead. Build the image once, from a ratchet checkout:

```bash
docker build --target cli -t ratchet-sandbox .
```

Then, in the repository you want fixed:

```bash
ratchet run "the tests fail, fix the bug" --sandbox docker
```

- **In the container:** the repository (read-write), no network, no host environment variables, no Linux capabilities, your
  user id. `.git` and the host `.venv` are mounted read-only.
- **On the host, as before:** the read and write tools, `git_commit`, and the model calls. Git hooks are disabled for all of them.
- **It fails closed:** if Docker or the image is missing, the run stops. `resume` keeps the sandbox.
- **Your dependencies** must be in the image, because a host virtualenv does not run in Linux. Make your own
  (`FROM ratchet-sandbox`, then `RUN pip install -r requirements.txt`) and pass `--sandbox-image`.
- **What it does not do:** code in the container can still read everything in the repository, including a `.env` file, and
  whatever it prints goes to the model. It can also change files in the repository, and there is no memory or disk limit.
  `pip install` and `git commit` through `run_shell` do not work there. The repository root must contain `.git`.
- **Model config:** ratchet reads `./ratchet.toml` from the directory you start it in, and it can set the API address. If
  that directory is the repository, code in the container can create or change that file, so check it before your next
  `run` or `resume`.

## Architecture

```mermaid
flowchart LR
  S([start]) --> P[plan<br/>planner role]
  P --> C[code<br/>coder role: one tool call]
  C -->|tool call| G{gate<br/>scope, shell policy,<br/>human approval}
  C -->|no tool call| V[verify<br/>harness re-runs tests]
  G -->|allowed| A[act<br/>idempotency log]
  G -->|denied / rejected| O
  A --> O[observe]
  O --> D{decide<br/>limits}
  V --> D
  D -->|continue| C
  D -->|done / failed / stopped| F[finish<br/>partial diff] --> E([end])
```

State is a typed dict checkpointed after every node, so a process killed at any point resumes at the next node. Details and the
reasoning behind each choice: [`decisions.md`](decisions.md). Agent-facing context for contributors: [`CLAUDE.md`](CLAUDE.md).

### Local development vs the hosted demo

One LiteLLM interface, two backends: Ollama (`qwen2.5-coder:7b`) for the CLI and tests; Groq for the hosted demo, which runs the
same graph in an AWS Lambda container image behind API Gateway (`infra/`, `.github/workflows/cd.yml`). That split is the point of
the provider layer: switching is `--model local` vs `--model groq`.

**Hosted-demo scope (deliberate).** Lambda has a 15-minute cap and only ephemeral `/tmp`, and API Gateway's integration limit is
29 seconds, so a run is capped at 10 steps or 20 seconds.
The demo runs only the bundled sample with a fixed task: running tests executes code next to the provider keys, so callers
supply neither. It is guarded by an API key, a 1 req/s throttle, a 300 requests/month quota, a stage-level throttle (the account limit of 10 concurrent executions leaves no room for a reservation), a
per-request token budget and a $1 AWS Budget alert. Deleting the CloudFormation stacks removes everything.

**Current status:** paused (the API key is disabled). When enabled it works with caveats. One recorded hosted run on the bundled sample fixed both bugs (8 steps, 18,793 tokens, 11.7 s in the handler) using two free-tier Groq keys from separate accounts. It is not reliable under repeat use: the free tier allows 8,000 tokens per minute per account, so a second run within about a minute usually hits the rate limit, and a cold start can push a run past API Gateway's 29-second limit.

## Testing, including non-determinism

`pytest -m "not live"` runs offline: unit tests for each tool, the idempotency log and every limit; integration tests that drive
the whole graph over a checked-in fixture project with known bugs using a scripted stand-in model; MCP tests against a real
server process; and crash/resume tests (kill between tool effect and checkpoint, restart in a fresh process).

Model output is not deterministic, so `tests/test_nondeterminism.py` runs the same task through randomized valid trajectories
and asserts **structural** properties (tests green, only the expected file changed, bounded step count) instead of exact
transcripts; `pytest -m live` repeats that with a real local model.

## Evaluation

25 bug-fix tasks over five toy repos (`python evals/run.py --model local`). Pass = the agent finished, the repo's own tests pass
on an independent re-run, and no test file was edited. Results, per task, in [`evals/reports`](evals/reports).

| Configuration (qwen2.5-coder:7b, local) | Passed | Easy | Medium | Hard | Tokens (25 tasks) |
|---|---|---|---|---|---|
| planner + coder | 9/25 | 5/8 | 4/13 | 0/4 | 1,422,720 |
| coder only | 10/25 | 6/8 | 4/13 | 0/4 | 1,270,695 |

One run per task at temperature 0, 25-step limit; a difference of one or two tasks is noise. Most failures hit the step limit,
usually by editing the same lines back and forth. Stronger models have not been evaluated.

An earlier run of these evals used Ollama's default 4096-token window, which silently truncated prompts (those reports are kept
as `*-ctx4096.md`). Fixing it did not raise the pass rate, so truncation was not the limit I expected it to be.

## Limitations

- Without `--sandbox docker`, tool execution is policy-checked subprocess isolation (allow/ask/deny list, stripped
  environment, cwd pinned, timeouts), and `pytest` runs repository code with your privileges. Use that mode only on
  repositories you trust. The sandbox is a container, not a virtual machine, and has the limits listed [above](#sandbox).
- Python is the only language mapped. Tests run with pytest in the project's `.venv` or `venv` if it has one (otherwise ratchet's
  own Python); `--test-cmd` replaces the command.
- Small local models are weak at subtle bugs; see the evaluation above. Anthropic/OpenAI profiles exist but have not been run
  through the evals.
- The shell policy is regex-based and conservative; it will deny some legitimate commands.
- The checkpointer is SQLite (single machine). Postgres is the upgrade path for shared state.
- `--via-mcp` keeps read-before-edit state in the server process, so after a resume the model may need to re-read a file once.

## License

MIT. See [LICENSE](LICENSE).
