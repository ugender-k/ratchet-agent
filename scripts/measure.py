"""Measurements for the showcase page. Everything here runs the real graph; A and C use the real local model.
Usage: python scripts/measure.py [trials]   ->  docs/data/measurements.json"""
import json
import os
import platform
import re
import shutil
import signal
import sqlite3
import statistics as st
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))
from conftest import FIX_PERCENT, FIX_TAX, FULL_FIX, READ, ScriptedLLM, git_init  # noqa: E402
from ratchet.config import load_model_config  # noqa: E402
from ratchet.graph import Limits  # noqa: E402
from ratchet.idempotency import IdempotencyLog  # noqa: E402
from ratchet.llm import LLM  # noqa: E402
from ratchet.runner import Runtime  # noqa: E402

TASK = "the tests fail, fix the bugs"
BIN = [sys.executable, "-m", "ratchet"]


def fresh_repo(tmp: Path) -> Path:
    r = tmp / "repo"
    shutil.copytree(ROOT / "tests/fixtures/sample_repo", r, ignore=shutil.ignore_patterns("__pycache__"))
    git_init(r)
    return r


def state_of(home: Path, tid: str) -> dict:
    rt = Runtime(None, ".", Limits(), db_dir=home)
    try:
        return rt.values(tid)
    finally:
        rt.close()


def newest_task(home: Path) -> str | None:
    db = home / "checkpoints.db"
    if not db.exists():
        return None
    try:
        row = sqlite3.connect(db).execute("SELECT thread_id FROM checkpoints ORDER BY rowid DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def trial_kill_resume() -> dict:
    tmp = Path(tempfile.mkdtemp())
    repo, home = fresh_repo(tmp), tmp / "home"
    env = {**os.environ, "RATCHET_HOME": str(home), "RATCHET_MODEL": "local"}
    t_start = time.time()
    p = subprocess.Popen([*BIN, "run", TASK, "--repo", str(repo), "--auto-approve", "write", "--no-interactive"], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    tid, killed = None, None
    while p.poll() is None and not killed:
        time.sleep(0.2)
        tid = tid or newest_task(home)
        if tid:
            try:
                s = state_of(home, tid)
            except Exception:
                continue
            if s.get("mutations", 0) >= 1 and s.get("step", 0) >= 2:  # first edit has landed and been checkpointed
                p.send_signal(signal.SIGKILL)
                killed = {"step": s["step"], "mutations": s["mutations"], "tokens": s["tokens"], "t": time.time() - t_start}
    p.wait()
    if not killed:
        return {"skipped": "run finished before it could be killed"}
    t0 = time.time()
    r = subprocess.Popen([*BIN, "resume", tid, "--no-interactive"], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first_step_s, steps_after, out = None, [], ""
    for line in r.stdout:  # type: ignore[union-attr]
        out += line
        m = re.search(r"step (\d+)", line)
        if m:
            steps_after.append(int(m.group(1)))
            first_step_s = first_step_s or time.time() - t0
    r.wait()
    resume_s = time.time() - t0
    final = state_of(home, tid)
    # baseline: no checkpoint -> start the same task over on the original (still buggy) project
    tmp2 = Path(tempfile.mkdtemp())
    repo2 = fresh_repo(tmp2)
    t1 = time.time()
    b = subprocess.run([*BIN, "run", TASK, "--repo", str(repo2), "--auto-approve", "write", "--no-interactive"],
                       env={**env, "RATCHET_HOME": str(tmp2 / "home")}, capture_output=True, text=True)
    restart_s = time.time() - t1
    bs = state_of(tmp2 / "home", newest_task(tmp2 / "home"))
    return {"killed_at_step": killed["step"], "tokens_before_kill": killed["tokens"],
            "resume_first_step_s": round(first_step_s or -1, 2), "resume_total_s": round(resume_s, 2),
            "resume_steps_run": len(steps_after), "steps_repeated": len(set(steps_after) & set(range(1, killed["step"] + 1))),
            "resume_ok": final.get("status") == "done" and bool(final.get("tests_passed")), "final_step": final.get("step"),
            "final_tokens": final.get("tokens"), "restart_total_s": round(restart_s, 2), "restart_steps": bs.get("step"),
            "restart_tokens": bs.get("tokens"), "restart_ok": bs.get("status") == "done" and bool(bs.get("tests_passed")),
            "restart_exit": b.returncode}


class NoLog(IdempotencyLog):  # the "naive" baseline: same graph, replay protection switched off
    def get(self, key):
        return None

    def intent(self, key):
        return None


def trial_replay(log_cls) -> dict:
    """Crash between 'tool ran' and 'checkpoint saved', then resume. Counts real executions of the edit."""
    tmp = Path(tempfile.mkdtemp())
    repo, home = fresh_repo(tmp), tmp / "home"
    executed: list[str] = []

    class Crash(log_cls):  # type: ignore[valid-type, misc]
        armed = True

        def put(self, key, tool, result):
            super().put(key, tool, result)
            if Crash.armed and tool == "edit_file":
                Crash.armed = False
                raise RuntimeError("killed")

    def factory(tb):
        def call(name, args, approved=False):
            if name == "edit_file":
                executed.append(args["search"])
            return tb.call(name, args, approved)
        return call

    rt = Runtime(ScriptedLLM(FULL_FIX), repo, Limits(), db_dir=home, call_tool_factory=factory, idem=Crash(home / "i.db"))
    try:
        rt.start("fix", task_id="t", auto_approve=["write"])
    except RuntimeError:
        pass
    rt.close()
    # after the crash a model that saw the checkpointed state asks for the next thing: the same pending edit is replayed by `act`
    llm = ScriptedLLM([READ("shop.py"), FIX_PERCENT, FIX_TAX, ("run_tests", {}), None])
    t0 = time.perf_counter()
    rt2 = Runtime(llm, repo, Limits(), db_dir=home, call_tool_factory=factory, idem=log_cls(home / "i.db"))
    out = rt2.resume("t")
    dt = time.perf_counter() - t0
    msgs = [m["content"] for m in out.state["messages"] if m.get("role") == "tool"]
    return {"edit_executions": len([e for e in executed if e == FIX_PERCENT[1]["search"]]),
            "replay_result": next((m[:60] for m in msgs if "cached" in m or "EDIT_NO_MATCH" in m or "EDIT_AMBIGUOUS" in m), "(none)"),
            "model_steps": out.state["step"], "finished_ok": out.ok, "resume_ms": round(dt * 1000)}


def trial_limits() -> list[dict]:
    rows = []
    for name, lim in [("max_steps=3", Limits(max_steps=3)), ("max_tokens=2500", Limits(max_tokens=2500)),
                      ("max_seconds=6", Limits(max_seconds=6.0))]:
        tmp = Path(tempfile.mkdtemp())
        repo = fresh_repo(tmp)
        rt = Runtime(LLM(load_model_config(env={"RATCHET_MODEL": "local"})), repo, lim, db_dir=tmp / "h")
        t0 = time.time()
        out = rt.start(TASK, auto_approve=["write"])
        v = out.state
        rows.append({"limit": name, "status": out.status, "reason": out.reason, "steps": v["step"], "tokens": v["tokens"],
                     "wall_s": round(time.time() - t0, 1), "active_s": round(v["elapsed"], 1),
                     "partial_diff_chars": len(v.get("final_diff", "")), "crashed": False})
    return rows


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    data = {"machine": {"python": platform.python_version(), "platform": platform.platform(), "model": "ollama_chat/qwen2.5-coder:7b"},
            "trials": n}
    data["kill_resume"] = [trial_kill_resume() for _ in range(n)]
    data["replay_naive"] = trial_replay(NoLog)
    data["replay_idempotent"] = trial_replay(IdempotencyLog)
    data["limits"] = trial_limits()
    out = ROOT / "docs" / "data" / "measurements.json"
    out.write_text(json.dumps(data, indent=1))
    ok = [t for t in data["kill_resume"] if "skipped" not in t]
    if ok:
        print("resume first step median s:", st.median(t["resume_first_step_s"] for t in ok))
    print(json.dumps(data["replay_naive"]), json.dumps(data["replay_idempotent"]), sep="\n")
