"""Shared run/resume driver: builds the graph, streams it, handles human-in-the-loop interrupts. Used by the CLI, the evals
and the Lambda handler so all three exercise the same code path."""
import hashlib
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .graph import Limits, build_graph, file_sha, initial_state
from .idempotency import IdempotencyLog
from .tools.toolbox import TEST_TIMEOUT, Toolbox

ALL_SCOPES = ["read", "write", "exec"]


def home() -> Path:
    return Path(os.environ.get("RATCHET_HOME") or Path.home() / ".ratchet")


def new_task_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


@dataclass
class Outcome:
    task_id: str
    status: str                      # done | failed | stopped | paused
    reason: str = ""
    state: dict = field(default_factory=dict)
    interrupt: dict | None = None    # set when status == "paused"

    @property
    def ok(self) -> bool:
        no_exec = "exec" not in self.state.get("scopes", ["exec"])  # read-only tasks never run the tests
        return self.status == "done" and (no_exec or bool(self.state.get("tests_passed")))


class Runtime:
    """Owns the SQLite checkpoint DB + idempotency log for one process."""

    def __init__(self, llm: Any, repo: str | Path, limits: Limits | None = None, db_dir: str | Path | None = None,
                 call_tool_factory: Callable | None = None, idem: IdempotencyLog | None = None,
                 planner: bool = True, allow_test_edits: bool = False,
                 test_cmd: str | None = None, test_timeout: float = TEST_TIMEOUT,
                 sandbox_image: str | None = None):
        d = Path(db_dir) if db_dir else home()
        d.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(d / "checkpoints.db"), check_same_thread=False)
        self.saver = SqliteSaver(self.conn)
        self.idem = idem or IdempotencyLog(d / "idempotency.db")
        self.llm = llm
        self.toolbox = Toolbox(repo, allow_test_edits, test_cmd, test_timeout, sandbox_image)
        call_tool = call_tool_factory(self.toolbox) if call_tool_factory else None
        self.graph = build_graph(llm, self.toolbox, limits or Limits(), self.saver, self.idem, call_tool, planner=planner)

    def close(self) -> None:
        self.conn.close()

    # ---- inspection ----------------------------------------------------------------------------------------
    def values(self, task_id: str) -> dict:
        return dict(self.graph.get_state({"configurable": {"thread_id": task_id}}).values)

    def threads(self) -> list[str]:
        rows = self.conn.execute("SELECT thread_id, MAX(rowid) m FROM checkpoints GROUP BY thread_id ORDER BY m DESC").fetchall()
        return [r[0] for r in rows]

    def undo(self, task_id: str, force: bool = False) -> tuple[list[str], list[str]]:
        """Put back the files the task wrote. Returns (restored, skipped because changed since). Commits and shell
        side effects are not undone."""
        v = self.values(task_id)
        restored, skipped = [], []
        for rel, old in v.get("originals", {}).items():
            path = self.toolbox.resolve(rel)
            now, left = file_sha(path), v.get("left", {}).get(rel)
            if left is None or now == (None if old is None else hashlib.sha256(old.encode()).hexdigest()):
                continue  # never written (rejected or failed), or already back
            if now != left and not force:
                skipped.append(rel)
                continue
            path.unlink(missing_ok=True) if old is None else path.write_bytes(old.encode())
            restored.append(rel)
        return restored, skipped

    # ---- driving -------------------------------------------------------------------------------------------
    def start(self, goal: str, task_id: str | None = None, scopes: list[str] | None = None, auto_approve: list[str] | None = None,
              on_event: Callable | None = None, approver: Callable[[dict], bool] | None = None,
              settings: dict | None = None) -> Outcome:
        tid = task_id or new_task_id()
        st = initial_state(tid, goal, str(self.toolbox.root), scopes or ALL_SCOPES, auto_approve or [], settings)
        return self._drive(tid, st, on_event, approver)

    def resume(self, task_id: str, decision: bool | None = None, on_event: Callable | None = None,
               approver: Callable[[dict], bool] | None = None, reopen: bool = True) -> Outcome:
        """Continue a thread. Pending approval: pass `decision`. Finished-by-limit/failed: reopen re-evaluates the (new) limits."""
        cfg = {"configurable": {"thread_id": task_id}}
        snap = self.graph.get_state(cfg)
        if not snap.values:
            raise KeyError(f"no such task {task_id!r}")
        waiting = [i for t in snap.tasks for i in t.interrupts]
        if waiting:
            if decision is None and approver is None:
                return Outcome(task_id, "paused", "approval needed", dict(snap.values), waiting[0].value)
            answer = decision if decision is not None else bool(approver and approver(waiting[0].value))
            inp: Any = Command(resume=answer)
            return self._drive(task_id, inp, on_event, approver)
        status = snap.values.get("status")
        if status == "done":
            return Outcome(task_id, "done", snap.values.get("reason", ""), dict(snap.values))
        if not snap.next and reopen:  # reached END via limit or failure: reopen at decide with fresh limits
            self.graph.update_state(cfg, {"status": "running", "reason": "", "nudges": 0, "pending": {}, "result": {}},
                                    as_node="observe")
        return self._drive(task_id, None, on_event, approver)

    def _drive(self, tid: str, inp: Any, on_event, approver) -> Outcome:
        cfg = {"configurable": {"thread_id": tid}, "recursion_limit": 1000}
        while True:
            paused = None
            for ev in self.graph.stream(inp, cfg, stream_mode="updates", durability="sync"):  # the default saves in the background, so `act` could run before `gate` is on disk
                if "__interrupt__" in ev:
                    paused = ev["__interrupt__"][0].value
                elif on_event:
                    for node, upd in ev.items():
                        on_event(node, upd or {})
            if paused is None:
                break
            if approver is None:
                return Outcome(tid, "paused", "approval needed", self.values(tid), paused)
            inp = Command(resume=bool(approver(paused)))
        v = self.values(tid)
        return Outcome(tid, v.get("status", "failed"), v.get("reason", ""), v)
