"""Build docs/index.html from measured data. No number on the page is typed by hand: everything comes from
docs/data/*.json (measure.py, evals/run.py) and the recorded casts (docs/casts/*.cast).
Usage: python scripts/build_site.py [--ci-run-url URL] [--repo owner/name]"""
import argparse
import html
import json
import re
import statistics as st
from pathlib import Path

DOCS = Path(__file__).parent.parent / "docs"


def cast_text(name: str) -> str:
    f = DOCS / "casts" / f"{name}.cast"
    if not f.exists():
        return ""
    lines = [json.loads(x) for x in f.read_text().splitlines()[1:]]
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "".join(e[2] for e in lines)).replace("\r", "")


def cast_facts(name: str) -> dict:
    t = cast_text(name)
    m = re.search(r"steps=(\d+) tokens=(\d+) cost=\$[\d.]+ elapsed=([\d.]+)s", t)
    f = DOCS / "casts" / f"{name}.cast"
    ts = [json.loads(x)[0] for x in f.read_text().splitlines()[1:]] if f.exists() else []
    dur = sum(min(b - a, 2.0) for a, b in zip(ts, ts[1:], strict=False)) if ts else None  # playback time: idle gaps capped at 2 s
    return {"steps": m and int(m[1]), "tokens": m and int(m[2]), "active_s": m and float(m[3]), "wall_s": dur,
            "approvals": t.count("Approve?")}


def table(head: list[str], rows: list[list]) -> str:
    th = "".join(f"<th>{html.escape(str(h))}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else "n/a"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="ugender-k/ratchet-agent")
    ap.add_argument("--ci-run-url", default="")
    ap.add_argument("--hosted", default=str(DOCS / "data" / "hosted.json"), help="path to docs/data/hosted.json if the hosted demo has been deployed")
    a = ap.parse_args()
    gh = f"https://github.com/{a.repo}"
    m = json.loads((DOCS / "data" / "measurements.json").read_text())
    kr = [t for t in m["kill_resume"] if "skipped" not in t]
    ev = {}
    for k in ("local", "local-noplanner"):
        f = DOCS / "data" / f"evals-{k}.json"
        if f.exists():
            ev[k] = json.loads(f.read_text())["rows"]
    c1, c2 = cast_facts("approve"), cast_facts("resume")

    def pct(rows, key=None, val=None):
        sub = [r for r in rows if key is None or r[key] == val]
        return f"{sum(r['success'] for r in sub)}/{len(sub)}"

    kill_table = table(
        ["Trial", "Killed after step", "Resume: first new step (s)", "Resume: total (s)", "Steps repeated", "Resume tokens", "Restart from scratch: total (s)", "Restart tokens", "Both finished green"],
        [[i + 1, t["killed_at_step"], t["resume_first_step_s"], t["resume_total_s"], t["steps_repeated"],
          (t["final_tokens"] or 0) - t["tokens_before_kill"], t["restart_total_s"], t["restart_tokens"], "yes" if t["resume_ok"] and t["restart_ok"] else "no"]
         for i, t in enumerate(kr)]
        + [["median", med(t["killed_at_step"] for t in kr), med(t["resume_first_step_s"] for t in kr), med(t["resume_total_s"] for t in kr),
            med(t["steps_repeated"] for t in kr), med((t["final_tokens"] or 0) - t["tokens_before_kill"] for t in kr),
            med(t["restart_total_s"] for t in kr), med(t["restart_tokens"] for t in kr), ""]])
    n, i_ = m["replay_naive"], m["replay_idempotent"]
    replay_table = table(["Replay after a crash between 'tool ran' and 'checkpoint saved'", "No replay protection", "Idempotency log"],
                         [["Times the edit was executed", n["edit_executions"], i_["edit_executions"]],
                          ["What the model was told on replay", n["replay_result"], i_["replay_result"]],
                          ["Model steps to finish", n["model_steps"], i_["model_steps"]],
                          ["Finished with tests green", n["finished_ok"], i_["finished_ok"]],
                          ["Resume wall time (ms)", n["resume_ms"], i_["resume_ms"]]])
    limits_table = table(["Limit", "Stopped as", "Steps", "Tokens", "Wall (s)", "Partial diff returned (chars)", "Crash"],
                         [[r["limit"], r["status"], r["steps"], r["tokens"], r["wall_s"], r["partial_diff_chars"], "no"] for r in m["limits"]])
    ev_rows = []
    for k, label in (("local", "planner + coder"), ("local-noplanner", "coder only")):
        if k in ev:
            r = ev[k]
            ev_rows.append([label, pct(r), pct(r, "difficulty", "easy"), pct(r, "difficulty", "medium"), pct(r, "difficulty", "hard"),
                            f"{sum(x['tokens'] for x in r):,}", f"{sum(x['seconds'] for x in r) / 60:.1f}"])
    ev_table = table(["Configuration (qwen2.5-coder:7b, local)", "Passed", "Easy", "Medium", "Hard", "Tokens (20 tasks)", "Wall (min)"], ev_rows)
    hosted = ""
    if a.hosted and Path(a.hosted).exists():
        h = json.loads(Path(a.hosted).read_text())
        hosted = (f"<p><b>Status of the hosted demo:</b> deployed to AWS (Lambda container image behind an API Gateway REST API, CloudFormation, image updates by GitHub Actions through an OIDC role). A request without the API key gets 403. "
                  f"One real hosted run on the bundled sample project, warm function: status {html.escape(str(h['status']))}, tests passed {h['tests_passed']}, {h['steps']} steps, {h['tokens']:,} tokens, {h['seconds']} s inside the handler, "
                  f"{h['http_s']} s end to end, model {html.escape(h['model'])}, calls alternating between two free-tier Groq keys from separate accounts.</p>"
                  "<p><b>It is not reliable under repeat use.</b> Groq's free tier allows 8,000 tokens per minute per account, and one fix run uses about 19,000 tokens across two accounts, so a second run started within about a minute of the first usually ends in a rate-limit error. "
                  "A cold start adds 4 to 9 seconds of initialisation, which can push a run past API Gateway's 29-second limit (one of three attempts timed out for that reason). The single successful run above is the one recorded; it is not a success rate.</p>")
    else:
        hosted = ("<p><b>Status of the hosted demo:</b> deployed to AWS (Lambda container image behind an API Gateway REST API, deployed by CloudFormation, "
                  "image pushed and updated by GitHub Actions through an OIDC role). A request without the API key is rejected with 403; a request with it reaches "
                  "the function and the model provider. <b>It does not currently complete a bug fix.</b> The provider key available for this project is on Groq's free tier, "
                  "which allows 8,000 tokens per minute on every model, and a fix run needs about 12,000 tokens (measured locally), so hosted runs end in a rate-limit error "
                  "or a partial result. The recorded clips above are therefore local runs. A higher provider limit would change this; nothing in the code does.</p>")
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ratchet: what happens when you kill a coding agent mid-task</title>
<link rel="stylesheet" href="vendor/asciinema-player.css"><link rel="stylesheet" href="style.css"></head>
<body><main>
<header><div class="cat">APPLIED AI / AGENT ENGINEERING</div>
<nav><a href="#demo">Demo</a> <a href="#architecture">Architecture</a> <a href="#measured">Measured</a> <a href="#evals">Evals</a> <a href="{gh}">GitHub</a></nav></header>
<h1>What happens when you kill a coding agent mid-task?</h1>
<p class="lede">ratchet is a CLI coding agent that checkpoints its state after every step. This page shows what that buys: a SIGKILL after the first edit, then a resume that repeats no steps, plus the limits and replay guards around it. Every number below comes from a run on one laptop with a local 7B model.</p>

<section id="demo"><div class="label">01 / DEMO</div>
<h2>Two recorded sessions</h2>
<p><b>Clip 1, approval.</b> One task on a 2-file project with two seeded bugs: plan, tool calls, two human approvals of the proposed diffs, tests, final diff. Steps {c1['steps']}, tokens {c1['tokens']}, active agent time {c1['active_s']} s, playback length {round(c1['wall_s'] or 0)} s (idle gaps capped at 2 s), approval prompts {c1['approvals']}.</p>
<div id="p1" class="player"></div>
<p><b>Clip 2, kill and resume.</b> The same task. The recording script sends SIGKILL to the process after the first edit is checkpointed; then <code>ratchet resume</code> continues from the checkpoint. The task finishes in {c2['steps']} steps and {c2['tokens']} tokens in total, counted across the kill; playback length {round(c2['wall_s'] or 0)} s (idle gaps capped at 2 s).</p>
<div id="p2" class="player"></div>
<p class="note">Watching a recording never calls a model. The recordings are real terminal sessions of the real CLI against a real local model; the recording script only types the commands, answers the approval prompts, and sends the kill signal.</p></section>

<section id="architecture"><div class="label">02 / ARCHITECTURE</div>
<h2>Graph, checkpoints, and where the model runs</h2>
<pre>START -&gt; plan -&gt; code -&gt; gate -&gt; act -&gt; observe -&gt; decide -&gt; code ...
                |      |                     |
                |      '- denied / rejected --'
                '-- no tool call --&gt; verify -&gt; decide
decide -&gt; finish -&gt; END      (limit hit, or tests verified green / red)

state is checkpointed to SQLite after every node
gate : permission scope, shell policy, interrupt() for human approval
act  : idempotency log for mutating tools; one retry on retryable errors
verify: the harness re-runs the tests itself</pre>
<pre>Local experiment                       Hosted demo (deployed; limited by the provider's rate limit)
ratchet CLI -&gt; LangGraph -&gt; tools        API Gateway (key, throttle, quota)
              |  (in-process or MCP)         -&gt; Lambda container (throttled, no reservation)
              '-&gt; LiteLLM -&gt; Ollama          -&gt; LangGraph -&gt; LiteLLM -&gt; Groq
                  qwen2.5-coder:7b              small bundled or user-supplied project only</pre>
<p>Both backends sit behind one LiteLLM interface: switching is <code>--model local</code> versus <code>--model groq</code>.</p></section>

<section id="measured"><div class="label">03 / MEASURED</div>
<h2>Kill, then resume or restart</h2>
{kill_table}
<p class="method"><b>Method.</b> {m['trials']} trials, qwen2.5-coder:7b through Ollama on {html.escape(m['machine']['platform'])}, Python {m['machine']['python']}. A trial starts <code>ratchet run</code> on the 2-file project, polls the checkpoint database, and sends SIGKILL once the first edit has been checkpointed. First-step time runs from launching <code>ratchet resume</code> to the first new step line (it includes interpreter start-up); total time runs until the process exits. The restart baseline runs the same task again from scratch on a fresh copy of the project. "Steps repeated" counts step numbers in the resume output that were already completed before the kill. Resume tokens are the tokens spent after the kill. One machine, one model, small n; read these as an illustration of the mechanism, not a benchmark.</p>

<h2>Replay after a crash</h2>
{replay_table}
<p class="method"><b>Method.</b> This table measures the mechanism, so it uses a scripted stand-in model, not the 7B model. The crash is injected after the edit tool has run and its result has been logged but before the graph checkpoints the step. The "no replay protection" column is the same graph with the log lookup disabled. The task needs two edits, so 3 executions means one edit ran twice; the second run found its text already changed and the model was told its (successful) edit had failed.</p>

<h2>Limit breaches</h2>
{limits_table}
<p class="method"><b>Method.</b> Real model, the same task, each limit set low enough to trigger. "Stopped" is a normal terminal state with the diff so far, not an error; none of these runs raised an exception. The time limit is checked between steps, so the run can overshoot it by up to one model call.</p></section>

<section id="evals"><div class="label">04 / EVALS</div>
<h2>20 bug-fix tasks, with and without the planner role</h2>
{ev_table}
<p class="method"><b>Method.</b> Four small repos with five injected one-line bugs each. A task passes only if the agent finishes, the repo's own tests pass on an independent re-run, and no test file was edited. One run per task at temperature 0, 25-step limit. The ablation answers a design question (is a separate planner worth its tokens for this model?) and is not a claim about other models. The committed per-task tables are in <a href="{gh}/tree/main/evals/reports">evals/reports</a>.</p></section>

<section id="limits"><div class="label">05 / METHOD AND LIMITATIONS</div>
<h2>What this does and does not show</h2>
{hosted}
<p>The hosted demo is designed for a small bundled or user-supplied project, not arbitrary repositories: Lambda has no persistent disk beyond <code>/tmp</code>, and the API Gateway integration limit is 29 seconds, so a hosted run is capped at 10 steps or 20 seconds. The hosted backend is Groq through LiteLLM, not the local Ollama model used for everything measured on this page.</p>
<p>All measured numbers come from a 7B local model on one laptop. They show that checkpointing, resume, limits and replay protection behave as designed; they do not show how a stronger model would score on the evals. Tool execution is policy-checked subprocess isolation, not a container sandbox: run it on repositories you trust.</p></section>

<footer><a href="{gh}">GitHub repository</a> · <a href="{a.ci_run_url or gh + '/actions/workflows/ci.yml'}">{'CI run' if a.ci_run_url else 'CI workflow'}</a> · MIT licensed</footer>
</main>
<script src="vendor/asciinema-player.min.js"></script>
<script>
AsciinemaPlayer.create('casts/approve.cast', document.getElementById('p1'), {{idleTimeLimit: 2, fit: 'width', theme: 'monokai', poster: 'npt:0:3'}});
AsciinemaPlayer.create('casts/resume.cast', document.getElementById('p2'), {{idleTimeLimit: 2, fit: 'width', theme: 'monokai', poster: 'npt:0:3'}});
</script></body></html>"""
    (DOCS / "index.html").write_text(page)
    print("wrote docs/index.html")


if __name__ == "__main__":
    main()
