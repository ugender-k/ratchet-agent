"""Eval runner. One command:  python evals/run.py [--model local|anthropic|openai|<litellm>] [--only id,id] [--max-steps 25]
Writes evals/reports/<model>.md (human report) and evals/results/<model>.json (raw, untracked)."""
import argparse
import json
import os
import re
import shutil
import statistics as st
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from ratchet.config import load_model_config  # noqa: E402
from ratchet.graph import Limits  # noqa: E402
from ratchet.llm import LLM  # noqa: E402
from ratchet.runner import Runtime  # noqa: E402
from tasks import PROMPT, TASKS  # noqa: E402


def pytest_ok(repo: Path) -> bool:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=repo,
                          capture_output=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}).returncode == 0


def make_workdir(task: dict, root: Path) -> Path:
    """Copy clean repo, inject the bug, git init. Raises if the bug is not exactly-once or does not break the tests."""
    repo = root / task["id"]
    shutil.copytree(HERE / "repos" / task["repo"], repo, ignore=shutil.ignore_patterns("__pycache__"))
    f = repo / task["file"]
    text = f.read_text()
    assert text.count(task["clean"]) == 1, f"{task['id']}: clean text must occur exactly once"
    f.write_text(text.replace(task["clean"], task["bug"]))
    assert not pytest_ok(repo), f"{task['id']}: bug does not break the tests"
    for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=e", "-c", "user.email=e@e", "commit", "-qm", "init"]):
        subprocess.run(["git", *c], cwd=repo, check=True, capture_output=True)
    return repo


class Meter:
    """Wraps the model to see what the harness otherwise can't: the largest prompt and replies cut off by a length limit."""

    def __init__(self, llm: LLM):
        self.llm, self.cfg, self.peak, self.cut = llm, llm.cfg, 0, 0

    def chat(self, messages, tools=None):
        r = self.llm.chat(messages, tools)
        self.peak = max(self.peak, r.prompt_tokens)
        self.cut += r.cut_off
        return r


def categorise(ok: bool, status: str, reason: str, tests_edited: bool) -> str:
    if ok:
        return "ok"
    if tests_edited:
        return "edited the tests"
    if status == "stopped":
        return reason.split(" reached")[0]
    return "gave up" if status == "failed" else status


def run_one(task: dict, llm: LLM, root: Path, max_steps: int, planner: bool = True) -> dict:
    repo = make_workdir(task, root)
    tests_before = {p.name: p.read_text() for p in repo.glob("test_*.py")}
    t0 = time.time()
    row = {"id": task["id"], "repo": task["repo"], "difficulty": task["difficulty"]}
    meter = Meter(llm)
    rt = Runtime(meter, repo, Limits(max_steps=max_steps), db_dir=root / "db" / repo.parent.name, planner=planner)
    try:
        out = rt.start(PROMPT, task_id=task["id"], auto_approve=["write"])  # unattended; shell/commit still need approval
    except Exception as e:  # provider outage etc.: record, keep going
        return {**row, "success": False, "reason": f"error: {type(e).__name__}: {str(e)[:120]}", "turns": 0, "tokens": 0,
                "cost": 0.0, "seconds": round(time.time() - t0, 1), "blocks": 0, "kind": "error", "errors": {},
                "peak_prompt": meter.peak, "cut_off": meter.cut}
    finally:
        rt.close()
    v = out.state
    tests_edited = any((repo / n).read_text() != t for n, t in tests_before.items())
    ok = out.status == "done" and bool(v.get("tests_passed")) and pytest_ok(repo) and not tests_edited
    reason = "ok" if ok else ("edited the tests" if tests_edited and v.get("tests_passed") else (out.reason or out.status))
    return {**row, "success": ok, "reason": reason[:120], "turns": v.get("step", 0), "tokens": v.get("tokens", 0),
            "cost": v.get("cost", 0.0), "seconds": round(time.time() - t0, 1), "blocks": v.get("blocks", 0),
            "kind": categorise(ok, out.status, out.reason, tests_edited), "peak_prompt": meter.peak, "cut_off": meter.cut,
            "errors": dict(Counter(c for m in v.get("messages", []) for c in re.findall(r"^ERROR\[(\w+)\]", str(m.get("content")), re.M)))}


def _tally(c: Counter) -> str:
    return ", ".join(f"{k} {v}" for k, v in c.most_common())


def report(rows: list[dict], model: str) -> str:
    n, ok = len(rows), [r for r in rows if r["success"]]
    runs = n // len({r["id"] for r in rows})
    out = [f"# Eval report: {model}", "",
           f"Tasks: {n // runs} bug-fix tasks over {len({r['repo'] for r in rows})} toy repos; success = agent finished, the repo's own tests pass "
           f"(re-run independently), and no test file was modified. {runs} run(s) per task, temperature 0.", "",
           "## Aggregate", "", f"- **Success: {len(ok)}/{n} ({100 * len(ok) / n:.0f}%)**"]
    if ok:
        out.append(f"- Turns to success: median {st.median(r['turns'] for r in ok):g}, mean {st.mean(r['turns'] for r in ok):.1f}")
    out += [f"- Tokens: {sum(r['tokens'] for r in rows):,} total, {sum(r['tokens'] for r in rows) // n:,} per task",
            f"- Cost: ${sum(r['cost'] for r in rows):.4f} total, ${sum(r['cost'] for r in rows) / n:.4f} per task"
            + (" (local model: litellm has no price, so $0 is not 'free of compute')" if not any(r['cost'] for r in rows) else ""),
            f"- Wall time: {sum(r['seconds'] for r in rows) / 60:.1f} min; safety blocks logged: {sum(r['blocks'] for r in rows)}",
            f"- Replies cut off by a length limit: {sum(r.get('cut_off', 0) for r in rows)}; largest prompt: {max(r.get('peak_prompt', 0) for r in rows):,} tokens",
            f"- Outcomes: {_tally(Counter(r.get('kind', '?') for r in rows))}",
            f"- Tool errors seen by the model: {_tally(sum((Counter(r.get('errors', {})) for r in rows), Counter())) or 'none'}", "",
            "| Group | Success |", "|---|---|"]
    for key in ("difficulty", "repo"):
        for g in sorted({r[key] for r in rows}):
            sub = [r for r in rows if r[key] == g]
            out.append(f"| {key}: {g} | {sum(r['success'] for r in sub)}/{len(sub)} |")
    out += ["", "## Per task", "", "| Task | Difficulty | Result | Turns | Tokens | Cost | Notes |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['id']} | {r['difficulty']} | {'PASS' if r['success'] else 'FAIL'} | {r['turns']} | {r['tokens']:,} | "
                   f"${r['cost']:.4f} | {'' if r['success'] else r['reason']} |")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="local")
    ap.add_argument("--only", default="")
    ap.add_argument("--max-steps", type=int, default=25)
    ap.add_argument("--no-planner", action="store_true", help="single-role ablation: skip the planner")
    ap.add_argument("--runs", type=int, default=1, help="Repeat each task this many times")
    ap.add_argument("--tag", default="", help="Suffix for the report name")
    a = ap.parse_args()
    llm = LLM(load_model_config(env={"RATCHET_MODEL": a.model}))
    only = set(filter(None, a.only.split(",")))
    tasks = [t for t in TASKS if not only or t["id"] in only]
    slug = re.sub(r"[^a-z0-9]+", "-", a.model.lower()).strip("-") + ("-noplanner" if a.no_planner else "") + (f"-{a.tag}" if a.tag else "")
    root = Path(tempfile.mkdtemp(prefix="eval-"))
    rows = []
    jobs = [(k, t) for k in range(a.runs) for t in tasks]
    for i, (k, t) in enumerate(jobs, 1):
        (root / str(k)).mkdir(exist_ok=True)
        r = run_one(t, llm, root / str(k), a.max_steps, not a.no_planner)
        rows.append(r)
        print(f"[{i}/{len(jobs)}] {r['id']:26} {'PASS' if r['success'] else 'FAIL'} turns={r['turns']} tokens={r['tokens']}", flush=True)
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"{slug}.json").write_text(json.dumps({"model": llm.cfg.model, "rows": rows}, indent=1))
    (HERE / "reports").mkdir(exist_ok=True)
    rep = HERE / "reports" / f"{slug}.md"
    rep.write_text(report(rows, llm.cfg.model))
    shutil.rmtree(root, ignore_errors=True)
    print(f"\nreport: {rep}")


if __name__ == "__main__":
    main()
