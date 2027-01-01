"""LangGraph orchestration.

  START -> plan -> code -> gate -> act -> observe -> decide -> code ...            (loop)
                     |      '-----------^(denied/rejected: result pre-filled)
                     '-> verify -> decide                                          (model stopped calling tools)
  decide -> finish -> END   on: step/time/token limit, or verified done/failed

plan   planner role (no tools): short plan from the goal + repo map.
code   coder role: one tool call (or a final answer).
gate   permission scope check, shell policy, human-in-the-loop interrupt() for destructive actions.
act    executes through the idempotency log (mutating tools), retries retryable errors once.
verify the harness re-runs the tests itself; the model's "done" is never trusted.
State is checkpointed after every node (SQLite), so a killed process resumes from the last node."""
import hashlib
import json
import operator
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Callable, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .idempotency import IdempotencyLog, make_key
from .llm import LLM
from .repomap import repo_map
from .tools import TOOL_DEFS
from .tools.toolbox import Toolbox, ToolResult

APPROVAL_CLASSES = ("write", "commit", "shell")  # what `--auto-approve` may name; there is no "all"
MAX_NUDGES = 2

PLANNER = """You are the planner of a coding agent. Given a task and a repo map, write a SHORT plan (at most 5 lines):
which files probably matter, what to check first, how to verify. Do not write code. Do not call tools."""
CODER = """You are the coder of a coding agent working in a git repo. Complete the task by reading code, editing it, and running tests.
Rules: call exactly one tool per turn. Never guess file contents or names. Never edit test files; the bug is in the source code.
Start with run_tests, then read the source module the failing test imports, then fix that source. edit_file needs `search` text that
appears exactly once. Run run_tests to verify. When tests pass, reply with a short plain-text summary and no tool call."""


@dataclass
class Limits:
    max_steps: int = 25          # model turns
    max_seconds: float = 300.0   # active wall-clock (time spent between kill and resume does not count)
    max_tokens: int = 200_000    # cumulative prompt + completion


class State(TypedDict, total=False):
    task_id: str
    goal: str
    repo: str
    scopes: list[str]
    auto_approve: list[str]
    messages: Annotated[list[dict], operator.add]
    plan: str
    pending: dict
    result: dict
    approved: bool
    pending_diff: str
    read_files: list[str]
    changed_files: list[str]
    originals: dict      # path -> content before the first write (None: did not exist); what `undo` restores
    left: dict           # path -> sha256 ratchet last left there, so `undo` never overwrites a later edit
    settings: dict       # how the run was started (model, limits, flags), so resume can repeat it
    diffs: list[str]
    step: int
    tokens: int
    cost: float
    elapsed: float
    mutations: int
    blocks: int
    nudges: int
    calls: list[str]     # signatures of calls made so far (repeat detection)
    repeat: bool
    tests_passed: bool | None
    status: str          # running | done | failed | stopped
    reason: str
    final_diff: str


def build_graph(llm: LLM, toolbox: Toolbox, limits: Limits, checkpointer: BaseCheckpointSaver | None,
                idem: IdempotencyLog | None = None, call_tool: Callable[..., ToolResult] | None = None, map_tokens: int = 1000, planner: bool = True):
    """call_tool(name, args, approved) -> ToolResult; defaults to the in-process Toolbox (MCP client plugs in here)."""
    idem = idem or IdempotencyLog()
    call_tool = call_tool or toolbox.call

    def sync(state: State) -> None:  # restore read/written memory after a resume in a fresh process
        toolbox.read = {toolbox.root / f for f in state.get("read_files", [])}
        toolbox.written = {toolbox.root / f for f in state.get("changed_files", [])}

    def specs(state: State) -> list[dict]:
        return [t.llm_spec() for t in TOOL_DEFS.values() if t.scope in state["scopes"]]

    def plan(state: State) -> dict:
        t0 = time.time()
        rmap = repo_map(toolbox.root, map_tokens)
        user = f"Task: {state['goal']}\n\nRepo map:\n{rmap}"
        if not planner:  # single-role mode: the coder works from the task and repo map alone
            return {"messages": [{"role": "system", "content": CODER}, {"role": "user", "content": user}], "plan": "", "tokens": 0,
                    "cost": 0.0, "elapsed": 0.0, "status": "running"}
        r = llm.chat([{"role": "system", "content": PLANNER}, {"role": "user", "content": user}], None)
        msgs = [{"role": "system", "content": CODER},
                {"role": "user", "content": f"{user}\n\nPlan from the planner:\n{r.content}"}]
        return {"messages": msgs, "plan": r.content, "tokens": r.prompt_tokens + r.completion_tokens, "cost": r.cost,
                "elapsed": time.time() - t0, "status": "running"}

    def code(state: State) -> dict:
        t0 = time.time()
        r = llm.chat(state["messages"], specs(state))
        c = r.tool_calls[0] if r.tool_calls else None
        return {"messages": [r.raw_message or {"role": "assistant", "content": r.content}],
                "pending": {"id": c.id, "name": c.name, "args": c.args} if c else None,
                "step": state.get("step", 0) + 1, "tokens": state["tokens"] + r.prompt_tokens + r.completion_tokens,
                "cost": state["cost"] + r.cost, "elapsed": state["elapsed"] + time.time() - t0, "result": {}}

    def after_code(state: State) -> str:
        return "gate" if state.get("pending") else "verify"

    def gate(state: State) -> dict:
        sync(state)
        p = state["pending"]
        name, args = p["name"], p["args"]
        deny = lambda code, msg, retry=False: {  # noqa: E731
            "result": ToolResult.fail(code, msg, retry).to_dict(), "blocks": state.get("blocks", 0) + 1}
        tdef = TOOL_DEFS.get(name)
        if tdef is None:
            return {"result": ToolResult.fail("UNKNOWN_TOOL", f"unknown tool {name!r}").to_dict()}
        if tdef.scope not in state["scopes"]:
            return deny("PERMISSION_DENIED", f"tool {name!r} needs scope {tdef.scope!r}; this task has {state['scopes']}")
        action, detail, diff, preview = None, "", "", None
        if name in ("edit_file", "write_file"):
            action, preview = "write", toolbox.preview(name, args)
        elif name == "git_commit":
            action, preview = "commit", toolbox.preview(name, args)
        elif name == "run_shell":
            from .safety import classify
            verdict, why = classify(str(args.get("cmd", "")))
            if verdict == "deny":
                return deny("POLICY_DENIED", f"{why}. Command not run: {args.get('cmd')!r}")
            if verdict == "ask":
                action, detail = "shell", why
                if shlex.split(str(args.get("cmd", "")))[:2] == ["git", "commit"]:
                    action = "commit"
        if tdef.scope == "write":
            if preview is None:
                action = None  # the tool will reject this itself with a typed error: nothing to approve
            else:
                diff = preview
        if action and action not in state.get("auto_approve", []):
            answer = interrupt({"action": action, "tool": name, "args": args, "diff": diff, "detail": detail})
            if not (answer is True or (isinstance(answer, dict) and answer.get("approved"))):
                return {"result": ToolResult.fail("HUMAN_REJECTED", "a human rejected this action; try a different approach").to_dict()}
        upd: dict[str, Any] = {"approved": action is not None, "pending_diff": diff if action in ("write",) else ""}
        if tdef.scope == "write" and preview is not None and name != "git_commit":
            # recorded here, checkpointed before `act` runs, so a crash mid-write cannot lose the original
            path = toolbox.resolve(str(args["path"]))
            rel = str(path.relative_to(toolbox.root))
            if rel not in state.get("originals", {}):
                old = path.read_bytes().decode() if path.is_file() else None
                upd["originals"] = {**state.get("originals", {}), rel: old}
        return upd

    def after_gate(state: State) -> str:
        return "observe" if state.get("result") else "act"

    def act(state: State) -> dict:
        t0 = time.time()
        sync(state)
        p = state["pending"]
        tdef = TOOL_DEFS[p["name"]]
        epoch = len(state.get("calls", []))  # unchanged by a crash replay, different for a deliberate repeat
        key = make_key(state["task_id"], p["name"], p["args"], epoch) if tdef.mutating else None
        res = idem.get(key) if key else None
        if res is None:
            expect = idem.intent(key) if key else None
            if expect:  # a previous attempt at this exact step never logged a result
                res = toolbox.recover(p["name"], p["args"], expect)
                if res:
                    res.cached = res.ok
            if res is None:
                if key and (expect := toolbox.intent(p["name"], p["args"])):
                    idem.begin(key, expect)
                res = call_tool(p["name"], p["args"], state.get("approved", False))
                if not res.ok and res.retryable and not tdef.mutating:  # a timed-out command may already have acted
                    res = call_tool(p["name"], p["args"], state.get("approved", False))
            if key:
                idem.put(key, p["name"], res)
        _track_reads(toolbox, p, res)  # keeps gate/read-before-edit correct even when tools run in a remote (MCP) process
        sig = f"{p['name']}|{json.dumps(p['args'], sort_keys=True)}"
        out: dict[str, Any] = {"calls": state.get("calls", []) + [sig], "repeat": sig in state.get("calls", []) and p["name"] != "run_tests",
                               "result": {**res.to_dict(), "cached": res.cached}, "read_files": sorted(
            str(f.relative_to(toolbox.root)) for f in toolbox.read), "changed_files": sorted(
            str(f.relative_to(toolbox.root)) for f in toolbox.written), "elapsed": state["elapsed"] + time.time() - t0,
            "approved": False}
        if res.ok and tdef.mutating:
            out["mutations"] = state.get("mutations", 0) + 1
        if res.ok and p["name"] in ("edit_file", "write_file"):
            path = toolbox.resolve(str(p["args"]["path"]))
            out["left"] = {**state.get("left", {}), str(path.relative_to(toolbox.root)): file_sha(path)}
        if res.ok and p["name"] in ("edit_file", "write_file") and state.get("pending_diff"):
            out["diffs"] = state.get("diffs", []) + [state["pending_diff"]]
        if not res.ok and res.error_code == "POLICY_DENIED":
            out["blocks"] = state.get("blocks", 0) + 1
        return out

    def observe(state: State) -> dict:
        p, res = state["pending"], ToolResult.from_dict(state["result"])
        text = res.text() + ("\n[cached result: this exact call already succeeded]" if state["result"].get("cached") else "")
        if state.get("repeat"):  # temperature-0 models can oscillate between two edits forever
            text = "NOTE: you already made this exact call earlier. Change your approach: re-read the code and rethink the cause.\n" + text
        if p["id"] == "text-call":  # fallback-parsed call has no provider tool_call id
            msg = {"role": "user", "content": f"Result of {p['name']}:\n{text}"}
        else:
            msg = {"role": "tool", "tool_call_id": p["id"], "content": text}
        upd: dict[str, Any] = {"messages": [msg], "pending": {}, "result": {}}
        if p["name"] == "run_tests" and res.ok:
            upd["tests_passed"] = res.output.startswith("exit=0")
        elif res.ok and TOOL_DEFS[p["name"]].scope == "write":
            upd["tests_passed"] = None  # code changed: previous test result is stale
        return upd

    def verify(state: State) -> dict:
        if "exec" not in state["scopes"]:  # running tests runs repo code; a task without exec ends on the model's report
            return {"status": "done", "reason": _last_text(state)}
        t0 = time.time()
        sync(state)
        res = toolbox.run_tests()
        ok = res.ok and res.output.startswith("exit=0")
        upd: dict[str, Any] = {"tests_passed": ok, "elapsed": state["elapsed"] + time.time() - t0}
        if ok:
            upd.update(status="done", reason=_last_text(state))
        elif state.get("nudges", 0) < MAX_NUDGES:
            upd.update(nudges=state.get("nudges", 0) + 1, messages=[{"role": "user", "content": (
                "The harness re-ran the tests and they still fail:\n" + res.text()[:1500] + "\nContinue working on the task.")}])
        else:
            upd.update(status="failed", reason="model stopped but the tests still fail")
        return upd

    def decide(state: State) -> dict:
        if state.get("status") in ("done", "failed"):
            return {}
        if state["step"] >= limits.max_steps:
            return {"status": "stopped", "reason": f"step limit reached ({state['step']}/{limits.max_steps})"}
        if state["elapsed"] >= limits.max_seconds:
            return {"status": "stopped", "reason": f"time limit reached ({state['elapsed']:.0f}s/{limits.max_seconds:.0f}s)"}
        if state["tokens"] >= limits.max_tokens:
            return {"status": "stopped", "reason": f"token budget reached ({state['tokens']}/{limits.max_tokens})"}
        return {}

    def after_decide(state: State) -> str:
        return "finish" if state.get("status") in ("done", "failed", "stopped") else "code"

    def finish(state: State) -> dict:  # partial results are always returned: diff so far + status
        sync(state)
        return {"final_diff": toolbox.changes()}

    g = StateGraph(State)
    for name, fn in [("plan", plan), ("code", code), ("gate", gate), ("act", act), ("observe", observe), ("verify", verify),
                     ("decide", decide), ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "code")
    g.add_conditional_edges("code", after_code, {"gate": "gate", "verify": "verify"})
    g.add_conditional_edges("gate", after_gate, {"observe": "observe", "act": "act"})
    g.add_edge("act", "observe")
    g.add_edge("observe", "decide")
    g.add_edge("verify", "decide")
    g.add_conditional_edges("decide", after_decide, {"finish": "finish", "code": "code"})
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)


def file_sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _track_reads(toolbox: Toolbox, pending: dict, res: ToolResult) -> None:
    if not res.ok:
        return
    if pending["name"] in ("read_file", "write_file", "edit_file"):
        path = toolbox.resolve(str(pending["args"].get("path")))
        toolbox.read.add(path)
        if pending["name"] != "read_file":
            toolbox.written.add(path)
    elif pending["name"] == "run_tests":
        toolbox.read |= {(toolbox.root / f).resolve() for f in re.findall(r"^--- (\S+) \(imported by failing", res.output, re.M)}


def _last_text(state: State) -> str:
    for m in reversed(state["messages"]):
        if m.get("role") == "assistant" and m.get("content"):
            return m["content"]
    return ""


def initial_state(task_id: str, goal: str, repo: str, scopes: list[str], auto_approve: list[str],
                  settings: dict | None = None) -> State:
    bad = [a for a in auto_approve if a not in APPROVAL_CLASSES]
    if bad:
        raise ValueError(f"cannot auto-approve {bad}; allowed action types: {list(APPROVAL_CLASSES)}")
    return State(task_id=task_id, goal=goal, repo=repo, scopes=scopes, auto_approve=auto_approve, messages=[], plan="",
                 pending={}, result={}, approved=False, pending_diff="", read_files=[], changed_files=[], originals={}, left={}, settings=settings or {}, diffs=[], step=0, tokens=0,
                 cost=0.0, elapsed=0.0, mutations=0, blocks=0, nudges=0, calls=[], repeat=False, tests_passed=None, status="running", reason="",
                 final_diff="")
