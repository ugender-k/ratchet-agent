"""AWS Lambda entrypoint for the hosted demo (API Gateway HTTP API, payload v2).

POST {"task": "...", "sample": true}                       run on the bundled sample project
POST {"task": "...", "files": {"path": "content", ...}}    run on a small user-supplied project (<= 40 files, <= 100 KB)
Runs unattended with hard limits; only `write` is pre-approved, so shell/commit actions that need a human come back as
`paused` and are never executed. Model: Groq via LiteLLM (RATCHET_MODEL=groq, GROQ_API_KEY)."""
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

MAX_FILES, MAX_BYTES = 40, 100_000
SAMPLE = Path(os.environ.get("SAMPLE_REPO_DIR", "/opt/sample_repo"))


def _resp(code: int, body: dict) -> dict:
    return {"statusCode": code, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def _workdir(req: dict) -> Path:
    root = Path(tempfile.mkdtemp(prefix="ratchet-", dir=os.environ.get("TMPDIR", "/tmp"))) / "repo"
    if req.get("files"):
        files = req["files"]
        if not isinstance(files, dict) or len(files) > MAX_FILES or sum(len(str(v)) for v in files.values()) > MAX_BYTES:
            raise ValueError(f"files must be an object with <= {MAX_FILES} files and <= {MAX_BYTES} bytes total")
        root.mkdir(parents=True)
        for rel, content in files.items():
            p = (root / rel).resolve()
            if not p.is_relative_to(root.resolve()) or ".git" in Path(rel).parts:
                raise ValueError(f"bad path: {rel}")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(content))
    elif req.get("sample"):
        shutil.copytree(SAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        raise ValueError("send either {'sample': true} or {'files': {...}}")
    for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=r", "-c", "user.email=r@r", "commit", "-qm", "init"]):
        subprocess.run(["git", *c], cwd=root, check=True, capture_output=True)
    return root


def handler(event: dict, context=None) -> dict:
    try:
        req = json.loads(event.get("body") or "{}") if "body" in event else event
        task = str(req.get("task") or "").strip()
        if not task or len(task) > 1000:
            return _resp(400, {"error": "task is required (<= 1000 chars)"})
        repo = _workdir(req)
    except (ValueError, json.JSONDecodeError) as e:
        return _resp(400, {"error": str(e)})
    t0 = time.time()
    limits = Limits(max_steps=int(os.environ.get("MAX_STEPS", 15)), max_seconds=float(os.environ.get("MAX_SECONDS", 120)),
                    max_tokens=int(os.environ.get("MAX_TOKENS", 60_000)))
    rt = Runtime(LLM(load_model_config(env={"RATCHET_MODEL": "groq", **os.environ})), repo, limits,
                 db_dir=repo.parent / "db")
    try:
        out = rt.start(task, auto_approve=["write"])
    except Exception as e:  # provider errors (rate limit, auth): report, don't 500 with a traceback
        return _resp(502, {"error": f"{type(e).__name__}: {str(e)[:300]}"})
    finally:
        rt.close()
        shutil.rmtree(repo.parent, ignore_errors=True)
    v = out.state
    return _resp(200, {"status": out.status, "reason": out.reason, "tests_passed": v.get("tests_passed"), "steps": v.get("step"),
                       "tokens": v.get("tokens"), "blocked_actions": v.get("blocks"), "plan": v.get("plan"),
                       "diff": v.get("final_diff"), "seconds": round(time.time() - t0, 1), "model": rt.llm.cfg.model})
