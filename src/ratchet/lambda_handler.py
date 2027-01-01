"""AWS Lambda entrypoint for the hosted demo (API Gateway REST API).

POST {"sample": true}   fix the bugs in the bundled sample project

Callers choose neither the code nor the task: the agent runs tests, which executes repository code next to the provider keys
(a test can read them from /proc), so nothing a caller sends may reach that code. Runs unattended with hard limits; only
`write` is pre-approved, so shell/commit actions come back as `paused` and are never executed. Model: Groq via LiteLLM."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .config import load_model_config
from .graph import Limits
from .llm import LLM
from .runner import Runtime

TASK = "the tests fail, fix the bugs"
SAMPLE = Path(os.environ.get("SAMPLE_REPO_DIR", "/opt/sample_repo"))


def _resp(code: int, body: dict) -> dict:
    return {"statusCode": code, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def _workdir() -> Path:
    root = Path(tempfile.mkdtemp(prefix="ratchet-", dir=os.environ.get("TMPDIR", "/tmp"))) / "repo"
    shutil.copytree(SAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=r", "-c", "user.email=r@r", "commit", "-qm", "init"]):
        subprocess.run(["git", *c], cwd=root, check=True, capture_output=True)
    return root


def handler(event: dict, context=None) -> dict:
    try:
        req = json.loads(event.get("body") or "{}") if "body" in event else event
    except json.JSONDecodeError as e:
        return _resp(400, {"error": str(e)})
    if not isinstance(req, dict) or req.get("sample") is not True or "files" in req:
        return _resp(400, {"error": "send {'sample': true}; the hosted demo only runs its bundled sample project"})
    repo = _workdir()
    t0 = time.time()
    limits = Limits(max_steps=int(os.environ.get("MAX_STEPS", 15)), max_seconds=float(os.environ.get("MAX_SECONDS", 120)),
                    max_tokens=int(os.environ.get("MAX_TOKENS", 60_000)))
    llm = LLM(load_model_config(env={"RATCHET_MODEL": "groq", **os.environ}), retries=0)  # no time to back off under 29 s
    rt = Runtime(llm, repo, limits,
                 db_dir=repo.parent / "db")
    try:
        out = rt.start(TASK, auto_approve=["write"])
    except Exception as e:  # provider errors (rate limit, auth): report, don't 500 with a traceback
        return _resp(502, {"error": f"{type(e).__name__}: {str(e)[:300]}"})
    finally:
        rt.close()
        shutil.rmtree(repo.parent, ignore_errors=True)
    v = out.state
    return _resp(200, {"status": out.status, "reason": out.reason, "tests_passed": v.get("tests_passed"), "steps": v.get("step"),
                       "tokens": v.get("tokens"), "blocked_actions": v.get("blocks"), "plan": v.get("plan"),
                       "diff": v.get("final_diff"), "seconds": round(time.time() - t0, 1), "model": rt.llm.cfg.model})
