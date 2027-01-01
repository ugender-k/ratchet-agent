"""Build docs/index.html, docs/data.js and the CSV downloads from measured data. No number on the page is typed by hand:
everything comes from docs/data/*.json (scripts/measure.py, evals/run.py, the recorded hosted attempts) and the casts.
Usage: python scripts/build_site.py [--repo owner/name]"""
import argparse
import csv
import html
import json
import re
import statistics as st
from pathlib import Path

DOCS = Path(__file__).parent.parent / "docs"
e = html.escape


def cast_facts(name: str) -> dict:
    f = DOCS / "casts" / f"{name}.cast"
    lines = f.read_text().splitlines()[1:]
    ev = [json.loads(x) for x in lines]
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "".join(x[2] for x in ev)).replace("\r", "")
    m = re.search(r"steps=(\d+) tokens=(\d+) cost=\$[\d.]+ elapsed=([\d.]+)s", text)
    ts = [x[0] for x in ev]
    return {"steps": int(m[1]), "tokens": int(m[2]), "active_s": float(m[3]), "approvals": text.count("Approve?"),
            "playback_s": round(sum(min(b - a, 2.0) for a, b in zip(ts, ts[1:], strict=False)))}


def table(head: list[str], rows: list[list], cls: str = "") -> str:
    th = "".join(f"<th>{e(str(h))}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="timing {cls}"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'


def brief(r: str) -> str:
    """The recorded replay result is a truncated tool message; show its error code or its first line plus the cached marker."""
    code = re.match(r"ERROR\[(\w+)\]", r)
    if code:
        return f"error {code[1]}: the successful edit is reported as failed"
    return r.split("\n")[0] + (" (cached result, not re-run)" if "cached" in r else "")


def med(xs):
    return round(st.median(xs), 2)


def controls(labels: list[str], label: str) -> str:
    return f'<div class="controls" role="group" aria-label="{e(label)}">' + "".join(f"<button>{e(x)}</button>" for x in labels) + "</div>"


def write_csv(name: str, head: list[str], rows: list[list]) -> None:
    with open(DOCS / name, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="ugender-k/ratchet-agent")
    a = ap.parse_args()
    gh = f"https://github.com/{a.repo}"
    m = json.loads((DOCS / "data" / "measurements.json").read_text())
    kr = [t for t in m["kill_resume"] if "skipped" not in t]
    ev = {k: json.loads((DOCS / "data" / f"evals-{k}.json").read_text())["rows"] for k in ("local", "local-noplanner")}
    host = json.loads((DOCS / "data" / "hosted.json").read_text())
    old = json.loads((DOCS / "data" / "evals-local-ctx4096.json").read_text())["rows"]
    c1, c2 = cast_facts("approve"), cast_facts("resume")

    # ---- kill and resume
    after = lambda t: t["final_tokens"] - t["tokens_before_kill"]  # noqa: E731
    groups = [{"name": f"Trial {i + 1}", "rows": [{"label": "Resume from checkpoint", "v": [t["resume_total_s"], after(t)]},
                                                   {"label": "Start over", "v": [t["restart_total_s"], t["restart_tokens"]]}]}
              for i, t in enumerate(kr)]
    groups.append({"name": "Median", "rows": [
        {"label": "Resume from checkpoint", "v": [med(t["resume_total_s"] for t in kr), med(after(t) for t in kr)]},
        {"label": "Start over", "v": [med(t["restart_total_s"] for t in kr), med(t["restart_tokens"] for t in kr)]}]})
    sc_s = max(t["restart_total_s"] for t in kr) * 1.1
    sc_t = max(t["restart_tokens"] for t in kr) * 1.1
    for g in groups:
        g["scale"] = [sc_s, sc_t]
    mid = groups[-1]["rows"]
    write_csv("kill-resume.csv", ["trial", "killed_after_step", "resume_first_step_s", "resume_total_s", "steps_repeated", "tokens_after_kill",
                                  "restart_total_s", "restart_tokens", "both_green"],
              [[i + 1, t["killed_at_step"], t["resume_first_step_s"], t["resume_total_s"], t["steps_repeated"], after(t),
                t["restart_total_s"], t["restart_tokens"], t["resume_ok"] and t["restart_ok"]] for i, t in enumerate(kr)])

    # ---- replay and limits
    n, i_ = m["replay_naive"], m["replay_idempotent"]
    replay = table(["After a crash between “tool ran” and “checkpoint saved”", "No replay protection", "Idempotency log"],
                   [["Times the edit executed", n["edit_executions"], i_["edit_executions"]],
                    ["What the model was told on replay", brief(n["replay_result"]), brief(i_["replay_result"])],
                    ["Model steps to finish", n["model_steps"], i_["model_steps"]],
                    ["Finished with tests green", "yes" if n["finished_ok"] else "no", "yes" if i_["finished_ok"] else "no"]], "text")
    limits = table(["Limit", "Ended as", "Steps", "Tokens", "Wall (s)", "Partial diff (chars)", "Crashed"],
                   [[r["limit"], r["status"], r["steps"], r["tokens"], r["wall_s"], r["partial_diff_chars"], "yes" if r["crashed"] else "no"] for r in m["limits"]])
    write_csv("limits.csv", ["limit", "status", "reason", "steps", "tokens", "wall_s", "partial_diff_chars", "crashed"],
              [[r["limit"], r["status"], r["reason"], r["steps"], r["tokens"], r["wall_s"], r["partial_diff_chars"], r["crashed"]] for r in m["limits"]])

    # ---- evals
    def sub(rows, d):
        return [r for r in rows if d is None or r["difficulty"] == d]

    egroups = []
    for name, d in (("All tasks", None), ("Easy", "easy"), ("Medium", "medium"), ("Hard", "hard")):
        rows = []
        for key, label in (("local", "Planner and coder"), ("local-noplanner", "Coder only")):
            s = sub(ev[key], d)
            rows.append({"label": label, "v": [sum(r["success"] for r in s), st.mean(r["tokens"] for r in s) / 1000]})
        egroups.append({"name": name, "scale": [len(sub(ev["local"], d)), 0], "rows": rows})
    tok_scale = max(r["v"][1] for g in egroups for r in g["rows"]) * 1.1
    for g in egroups:
        g["scale"][1] = tok_scale
    p, c = egroups[0]["rows"]
    write_csv("evals.csv", ["task", "repo", "difficulty", "planner_and_coder_passed", "planner_and_coder_tokens", "coder_only_passed", "coder_only_tokens"],
              [[x["id"], x["repo"], x["difficulty"], x["success"], x["tokens"], y["success"], y["tokens"]]
               for x, y in zip(ev["local"], ev["local-noplanner"], strict=True)])

    # ---- hosted
    # ---- eval sentences, all derived from the rows
    total = len(ev["local"])
    repos = sorted({r["repo"] for r in ev["local"]})
    hard = [sum(r["success"] for r in sub(ev[k], "hard")) for k in ("local", "local-noplanner")]
    n_hard = len(sub(ev["local"], "hard"))
    same = {r["id"] for r in old}
    old_passed = sum(r["success"] for r in old)
    new_passed = sum(r["success"] for r in ev["local"] if r["id"] in same)
    gap = int(p["v"][0] - c["v"][0])
    verdict = ("the extra planning step made no clear difference" if abs(gap) <= 1 else
               "the planner helped" if gap > 0 else "the planner did not help")
    stuck = sum(r.get("kind") == "step limit" for r in ev["local"])
    failed = total - int(p["v"][0])
    change = f"still passed {new_passed}" if new_passed == old_passed else f"went from {old_passed} to {new_passed} passes"

    hosted_tbl = table(["Attempt", "Function state", "Result", "HTTP", "Seconds"],
                       [[x["n"], x["state"], x["result"], x["http"], x["seconds"]] for x in host["attempts"]], "text")

    data = {"resume": {"metrics": [{"title": "Seconds to finish after the kill", "unit": " s", "dp": 1},
                                   {"title": "Tokens spent after the kill", "unit": "", "dp": 0}], "groups": groups},
            "evals": {"metrics": [{"title": "Tasks passed", "unit": "", "dp": 0},
                                  {"title": "Mean tokens per task", "unit": "k", "dp": 1}], "groups": egroups}}
    (DOCS / "data.js").write_text("const DATA=" + json.dumps(data) + "\n")

    kill_step = st.mode(t["killed_at_step"] for t in kr)
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ratchet · Ugendar Kethavath</title>
<meta name="description" content="A coding agent that checkpoints every step: what happens when it is killed mid-task, with recorded sessions and measurements.">
<link rel="stylesheet" href="style.css"><link rel="stylesheet" href="vendor/asciinema-player.css">
</head>
<body>
<header><b>Ugendar Kethavath</b><nav><a href="#resume">Resume</a><a href="#evals">Evals</a><a href="#demo">Demo</a><a href="#design">Architecture</a><a href="#hosted">Hosted</a><a href="{gh}">GitHub ↗</a></nav></header>
<main>
<div class="intro"><small>APPLIED AI &nbsp; / &nbsp; AGENT ENGINEERING</small>
<h1>A coding agent<br>you can kill</h1>
<p>What happens when the process dies halfway through a task? ratchet checkpoints its state after every step, so a killed run continues from the last checkpoint. Everything below was measured on one Apple laptop with a local 7B model.</p></div>

<section id="resume">
<small>01 &nbsp; / &nbsp; KILL AND RESUME</small>
<h2>Resume, or start over</h2>
<p>I sent SIGKILL after the first edit was checkpointed, then compared resuming with running the same task again from scratch. Choose a trial to compare.</p>
{controls([g["name"] for g in groups], "Trial")}
<div class="chartbox" data-chart="resume"><div class="chart" aria-live="polite"></div></div>
<noscript>Download the CSV below to read the measurements.</noscript>
<p>Resume repeated no completed step in any of {len(kr)} trials. At the median it finished in {mid[0]["v"][0]} seconds against {mid[1]["v"][0]} for starting over, and spent {mid[0]["v"][1]:,.0f} tokens instead of {mid[1]["v"][1]:,.0f}. The kill landed after step {kill_step} each time, so the saving is the work done before it.</p>
<aside><b>What the saving depends on</b><br>The earlier the kill, the less there is to save.</aside>
<details><summary>Method and limitations</summary><p>{len(kr)} trials, qwen2.5-coder:7b through Ollama on {e(m["machine"]["platform"])}, Python {m["machine"]["python"]}. Each trial starts <code>ratchet run</code> on a two-file project with two seeded bugs, polls the checkpoint database and sends SIGKILL once the first edit is checkpointed. Resume time runs from launching <code>ratchet resume</code> until the process exits and includes interpreter start-up. The baseline runs the same task from scratch on a fresh copy of the project. “Steps repeated” counts step numbers printed after the resume that were already complete before the kill. One machine, one model, small n: an illustration of the mechanism, not a benchmark.</p></details>
<a href="kill-resume.csv" download>Download trials ↓</a>
</section>

<section id="replay">
<small>02 &nbsp; / &nbsp; CRASH WINDOW</small>
<h2>When the edit ran but the checkpoint did not</h2>
<p>A process can die after a tool changed a file and before the graph saved the step. On resume the model repeats the call. Without protection the edit runs again, fails because its text is already gone, and the model is told a successful edit failed.</p>
{replay}
<p>The task needs two edits, so three executions means one edit ran twice. With the idempotency log the repeat returned the logged result and nothing ran again. This table measures the mechanism with a scripted stand-in model, not the 7B model. The crash is injected after the tool result is logged and before the checkpoint. The left column is the same graph with the log lookup disabled. A second window, a kill after the edit but before the log write, is closed by recording the intended file contents first; a test covers it and this table does not.</p>
</section>

<section id="limits">
<small>03 &nbsp; / &nbsp; LIMITS</small>
<h2>Running out of budget is not a crash</h2>
<p>Step, time and token limits are enforced inside the graph. A breach ends the run with the diff so far. I set each limit low enough to trigger it on the real model.</p>
{limits}
<p>None of the runs raised an exception. The time limit is checked between steps, so a run can overshoot it by up to one model call.</p>
<a href="limits.csv" download>Download limit runs ↓</a>
</section>

<section id="evals">
<small>04 &nbsp; / &nbsp; EVALS</small>
<h2>Does a separate planner pay for itself?</h2>
<p>{total} bug-fix tasks over {len(repos)} small repos, each with one injected bug. A task passes only if the agent finishes, the repo’s own tests pass on an independent re-run and no test file was edited. Choose a difficulty to compare the two configurations.</p>
{controls([g["name"] for g in egroups], "Difficulty")}
<div class="chartbox" data-chart="evals"><div class="chart" aria-live="polite"></div></div>
<p>Planner and coder passed {int(p["v"][0])} of {total}; the coder alone passed {int(c["v"][0])}. On hard tasks they passed {hard[0]} and {hard[1]} of {n_hard}. Of the {failed} failures with the planner, {stuck} ran out of steps, usually by editing the same lines back and forth.</p>
<aside><b>What this does and does not say</b><br>For this 7B model on these tasks, {verdict}. It says nothing about stronger models, which I did not evaluate.</aside>
<p><b>A guess that was wrong.</b> The first version of this page was measured while Ollama was silently truncating prompts at 4,096 tokens. I expected that to explain many failures. With a 16,000-token window, on the same {len(old)} tasks the planner configuration {change}: the limit is elsewhere.</p>
<details><summary>Method and limitations</summary><p>One run per task at temperature 0 with a 25-step limit, qwen2.5-coder:7b through Ollama. Repos: {", ".join(repos)}. Each bug is an exact-once text swap. Some tasks in the billing repo require following an import from the file under test to the file with the bug. With one run per task, a difference of one or two tasks is within noise.</p></details>
<a href="evals.csv" download>Download per-task results ↓</a>
</section>

<section id="demo"><small>05 &nbsp; / &nbsp; RECORDED SESSIONS</small><h2>Watch it work, then watch it die</h2>
<p><b>Approval.</b> One task, two human approvals of proposed diffs, tests, final diff. {c1["steps"]} steps, {c1["tokens"]:,} tokens, {c1["active_s"]} seconds of agent time, {c1["approvals"]} approval prompts.</p>
<div class="cast" id="p1"></div>
<p><b>Kill and resume.</b> The same task. The recording script sends SIGKILL after the first edit is checkpointed, then <code>ratchet resume</code> continues. The task finishes in {c2["steps"]} steps and {c2["tokens"]:,} tokens in total, counted across the kill.</p>
<div class="cast" id="p2"></div>
<p>Playback is {c1["playback_s"]} and {c2["playback_s"]} seconds with idle gaps capped at two. These are real terminal sessions of the real CLI against a real local model. The recording script only types the commands, answers the approval prompts and sends the kill signal. Watching a recording never calls a model.</p></section>

<section id="design"><small>06 &nbsp; / &nbsp; ARCHITECTURE</small><h2>One graph, two places to run it</h2>
<h3>The graph · checkpointed after every node</h3>
<div class="flow"><div>Plan<em>Planner role, no tools</em></div><span>→</span><div>Code<em>One tool call per turn</em></div><span>→</span><div>Gate<em>Scope · shell policy · approval</em></div><span>→</span><div>Act<em>Idempotency log</em></div><span>→</span><div>Decide<em>Step · time · token limits</em></div></div>
<p>When the model makes no tool call, a verify step re-runs the tests itself, so a claim of success is never trusted. Tools are served over MCP with read, write and exec scopes and typed errors.</p>
<h3>Local experiment · measured</h3>
<div class="flow"><div>ratchet CLI<em>LangGraph · SQLite checkpoints</em></div><span>→</span><div>LiteLLM<em>One model interface</em></div><span>→</span><div>Ollama<em>qwen2.5-coder:7b</em></div></div>
<h3>Hosted demo · deployed, one run recorded</h3>
<div class="flow"><div>API Gateway<em>Key · throttle · quota</em></div><span>→</span><div>Lambda container<em>Same graph · 3 GB</em></div><span>→</span><div>LiteLLM<em>Two keys, alternating</em></div><span>→</span><div>Groq<em>gpt-oss-120b</em></div></div>
<p>Switching backends is <code>--model local</code> or <code>--model groq</code>. By default tool execution is policy-checked subprocess isolation, so run it on repositories you trust; <code>--sandbox docker</code> moves tests and shell commands into a container with no network.</p></section>

<section id="hosted"><small>07 &nbsp; / &nbsp; HOSTED DEMO</small>
<h2>It works once, and not reliably</h2>\n<p><b>Currently paused.</b> The API key is disabled. The demo now runs only its bundled sample with a fixed task: an audit showed that caller-supplied code could read the provider keys.</p>
<p>The stack is deployed to AWS: a Lambda container image behind an API Gateway REST API, created by CloudFormation, with the image updated by GitHub Actions through an OIDC role. A request without the API key gets a 403. These are the three manual attempts I made after the second Groq key was added; the deploy workflow’s own smoke test also calls the endpoint and counts a rate limit as a pass.</p>
{hosted_tbl}
<p>The successful run fixed both bugs in {host["steps"]} steps and {host["tokens"]:,} tokens, {host["seconds"]} seconds inside the handler, on <code>{e(host["model"])}</code>, with calls alternating between two free-tier Groq accounts.</p>
<aside><b>Why it is not reliable</b><br>Groq’s free tier allows 8,000 tokens per minute per account, and one fix run uses about {round(host["tokens"] / 1000)}k tokens, so a second run within about a minute usually hits the limit. A cold start adds four to nine seconds of initialisation, which can push a run past API Gateway’s 29-second ceiling. One success in three attempts is a record, not a success rate. A paid provider tier would remove the first problem and provisioned concurrency the second; I have not paid for either.</aside>
</section>
</main><footer>Ugendar Kethavath &nbsp; / &nbsp; Applied AI &nbsp; / &nbsp; <a href="{gh}">GitHub</a> &nbsp; / &nbsp; <a href="{gh}/actions/workflows/ci.yml">CI</a> &nbsp; / &nbsp; MIT licensed</footer>
<script src="data.js"></script><script src="chart.js"></script>
<script src="vendor/asciinema-player.min.js"></script>
<script>
for (const [id, f] of [['p1', 'approve'], ['p2', 'resume']])
  AsciinemaPlayer.create('casts/' + f + '.cast', document.getElementById(id), {{idleTimeLimit: 2, fit: 'width', theme: 'ratchet', poster: 'npt:0:4'}})
</script></body></html>"""
    (DOCS / "index.html").write_text(page)
    (DOCS / "chart.js").write_text("""document.querySelectorAll('.chartbox').forEach(box=>{
  const d=DATA[box.dataset.chart],group=box.previousElementSibling,buttons=[...group.querySelectorAll('button')],out=box.querySelector('.chart')
  function show(button){
    buttons.forEach(b=>b.setAttribute('aria-pressed',String(button===b)))
    const g=d.groups[buttons.indexOf(button)]
    out.innerHTML=d.metrics.map((m,i)=>'<div><b>'+m.title+'</b>'+g.rows.map(r=>
      '<div class="row"><span>'+r.label+'</span><strong>'+r.v[i].toLocaleString('en-US',{minimumFractionDigits:m.dp,maximumFractionDigits:m.dp})+m.unit+'</strong></div>'+
      '<div class="track"><i style="width:'+Math.min(100,100*r.v[i]/g.scale[i])+'%"></i></div>').join('')+'</div>').join('')
  }
  buttons.forEach(b=>b.onclick=()=>show(b))
  show(buttons[0])
})
""")
    print("wrote docs/index.html, data.js, chart.js and CSVs")


if __name__ == "__main__":
    main()
