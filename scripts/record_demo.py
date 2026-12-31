"""Record the two demo clips as asciicast v2 files (docs/casts/*.cast). The commands, the model, the checkpoints and the
SIGKILL are all real; this script only types the commands, answers the approval prompts and sends the kill signal.

  clip 1  approve:  one task, plan -> tool calls -> two human approvals -> tests -> final diff
  clip 2  resume:   the same task, process SIGKILLed after the first edit is checkpointed, then `ratchet resume`

Usage: python scripts/record_demo.py [approve|resume|all]"""
import json
import os
import pty
import re
import select
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
OUT = ROOT / "docs" / "casts"
COLS, ROWS = 100, 32
TASK = "the tests fail, fix the bugs"


class Term:
    """A real bash in a pty; everything it prints is timestamped into a .cast."""

    def __init__(self, cwd: Path, env: dict):
        self.events, self.buf, self.t0 = [], "", time.time()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            os.execve("/bin/bash", ["bash", "--norc", "--noprofile"], {**env, "PS1": "$ ", "TERM": "xterm-256color",
                                                                        "BASH_SILENCE_DEPRECATION_WARNING": "1",
                                                                        "COLUMNS": str(COLS), "LINES": str(ROWS)})
        import fcntl
        import struct
        import termios
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        self.pump(1.0)

    def pump(self, secs: float = 0.2) -> None:
        end = time.time() + secs
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    data = os.read(self.fd, 8192)
                except OSError:
                    return
                if not data:
                    return
                s = data.decode(errors="replace")
                self.events.append([round(time.time() - self.t0, 3), "o", s])
                self.buf += s

    def type(self, text: str, delay: float = 0.035) -> None:
        for ch in text:
            os.write(self.fd, ch.encode())
            self.pump(delay)

    def run(self, cmd: str, wait_for: str | None = None, timeout: float = 240, on_tick=None) -> None:
        mark = len(self.buf)
        self.type(cmd)
        self.pump(0.4)
        os.write(self.fd, b"\r")
        end = time.time() + timeout
        while time.time() < end:
            self.pump(0.2)
            tail = self.buf[mark:]
            if on_tick:
                on_tick(tail)
            if re.search(r"\r\n\$ $", tail) and "\n" in tail.split(cmd, 1)[-1]:
                break
        self.pump(0.8)

    def save(self, path: Path, title: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            f.write(json.dumps({"version": 2, "width": COLS, "height": ROWS, "timestamp": int(self.t0), "title": title,
                                "idle_time_limit": 2.0}) + "\n")
            for e in self.events:
                f.write(json.dumps(e) + "\n")

    def close(self) -> None:
        try:
            os.write(self.fd, b"exit\r")
            self.pump(0.3)
            os.waitpid(self.pid, 0)
        except OSError:
            pass


def workspace() -> tuple[Path, dict]:
    tmp = Path(tempfile.mkdtemp())
    repo = tmp / "shop"
    shutil.copytree(ROOT / "tests/fixtures/sample_repo", repo, ignore=shutil.ignore_patterns("__pycache__"))
    for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=demo", "-c", "user.email=demo@example.com", "commit", "-qm", "initial"]):
        subprocess.run(["git", *c], cwd=repo, check=True, capture_output=True)
    bindir = tmp / "bin"
    bindir.mkdir()
    (bindir / "ratchet").symlink_to(ROOT / ".venv/bin/ratchet")
    env = {"PATH": f"{bindir}:{ROOT / '.venv/bin'}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp),
           "RATCHET_HOME": str(tmp / "state"), "RATCHET_MODEL": "local", "PYTHONWARNINGS": "ignore"}
    return repo, env


def clip_approve() -> None:
    repo, env = workspace()
    t = Term(repo, env)
    answered = {"n": 0}

    def tick(tail: str) -> None:
        if tail.count("Approve?") > answered["n"] and re.search(r"Approve\? .*: $", tail):
            answered["n"] += 1
            t.pump(2.0)  # a person reads the diff
            os.write(t.fd, b"y\r")

    t.run(f'ratchet run "{TASK}"', on_tick=tick)
    t.run("git diff --stat")
    t.run("python -m pytest -q 2>&1 | tail -3")
    t.save(OUT / "approve.cast", "ratchet: plan, tool calls, human approval, tests, diff")
    t.close()
    print("approvals answered:", answered["n"])


def clip_resume() -> None:
    repo, env = workspace()
    t = Term(repo, env)
    state = {"killed": None}
    db = Path(env["RATCHET_HOME"]) / "checkpoints.db"

    def tick(tail: str) -> None:
        if state["killed"] or not db.exists():
            return
        try:
            row = sqlite3.connect(db).execute("SELECT thread_id FROM checkpoints ORDER BY rowid DESC LIMIT 1").fetchone()
            if not row:
                return
            sys.path.insert(0, str(ROOT / "src"))
            from ratchet.graph import Limits
            from ratchet.runner import Runtime
            rt = Runtime(None, ".", Limits(), db_dir=env["RATCHET_HOME"])
            v = rt.values(row[0])
            rt.close()
        except Exception:
            return
        if v.get("mutations", 0) >= 1 and v.get("step", 0) >= 2:
            pids = subprocess.run(["pgrep", "-f", f"ratchet run {TASK}"], capture_output=True, text=True).stdout.split()
            pids = [p for p in pids if int(p) != os.getpid()]
            if pids:
                state["killed"] = {"task": row[0], "step": v["step"], "mutations": v["mutations"]}
                os.kill(int(pids[-1]), signal.SIGKILL)

    t.run(f'ratchet run "{TASK}" --auto-approve write', on_tick=tick)
    if not state["killed"]:
        print("run finished before the kill; clip discarded")
        t.close()
        return
    t.run("git diff --stat    # the first edit is already on disk")
    t.run("ratchet tasks")
    t.run(f"ratchet resume {state['killed']['task'][:15]}")
    t.run("python -m pytest -q 2>&1 | tail -3")
    t.save(OUT / "resume.cast", "ratchet: SIGKILL mid-task, then resume from the checkpoint")
    t.close()
    print("killed:", state["killed"])


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("approve", "all"):
        clip_approve()
    if which in ("resume", "all"):
        clip_resume()
