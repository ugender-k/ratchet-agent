import time

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from conftest import FIX_PERCENT, FIX_TAX, FULL_FIX, READ, ScriptedLLM, forever
from ratchet.graph import Limits
from ratchet.idempotency import IdempotencyLog
from ratchet.runner import Runtime


def run(repo, home, script, limits=None, **kw):
    llm = script if isinstance(script, ScriptedLLM) else ScriptedLLM(script)
    rt = Runtime(llm, repo, limits or Limits(), db_dir=home)
    return rt, rt.start("the tests fail, fix the bugs", **kw)


# ---- happy path -----------------------------------------------------------------------------------------------
def test_full_run_fixes_fixture_with_write_auto_approved(repo, home):
    rt, out = run(repo, home, FULL_FIX, auto_approve=["write"])
    assert out.ok and out.status == "done" and out.state["tests_passed"] is True
    assert len(out.state["diffs"]) == 2 and "shop.py" in out.state["final_diff"] and out.state["plan"]
    assert out.state["step"] == 6 and out.state["mutations"] == 2


def test_harness_does_not_trust_the_model(repo, home):
    """Model declares victory immediately; the harness re-runs the tests, sees red, nudges, and finally fails."""
    rt, out = run(repo, home, [None, None, None])
    assert out.status == "failed" and out.state["tests_passed"] is False and out.state["nudges"] == 2


# ---- limits (enforced in the graph; graceful stop with partial results) ---------------------------------------
def test_step_limit_stops_gracefully_with_partial_diff(repo, home):
    script = [READ("shop.py"), FIX_PERCENT] + [("git_status", {})] * 20
    rt, out = run(repo, home, script, Limits(max_steps=5), auto_approve=["write"])
    assert out.status == "stopped" and "step limit" in out.reason and out.state["step"] == 5
    assert "(1 - val / 100)" in out.state["final_diff"]  # the one edit that landed is returned, not lost


def test_token_limit(repo, home):
    rt, out = run(repo, home, ScriptedLLM(forever(), tokens=1000), Limits(max_tokens=2500))
    assert out.status == "stopped" and "token budget" in out.reason and out.state["tokens"] >= 2500


def test_time_limit(repo, home):
    rt, out = run(repo, home, ScriptedLLM(forever()), Limits(max_seconds=0.0))
    assert out.status == "stopped" and "time limit" in out.reason


def test_limit_stop_can_be_resumed_with_higher_limits(repo, home):
    llm = ScriptedLLM([READ("shop.py"), FIX_PERCENT, FIX_TAX, ("run_tests", {}), None])
    rt, out = run(repo, home, llm, Limits(max_steps=2), auto_approve=["write"])
    assert out.status == "stopped" and out.state["step"] == 2
    tid = out.task_id
    rt.close()
    rt2 = Runtime(llm, repo, Limits(max_steps=10), db_dir=home)  # same script continues; new limits
    out2 = rt2.resume(tid)
    assert out2.ok and out2.state["step"] == 5


# ---- permission scopes ----------------------------------------------------------------------------------------
def test_read_only_task_cannot_write_or_exec_even_if_model_asks(repo, home):
    before = (repo / "shop.py").read_text()
    script = [READ("shop.py"), FIX_PERCENT, ("run_shell", {"cmd": "ls"}), ("run_tests", {}), None, None, None]
    rt, out = run(repo, home, script, scopes=["read"], auto_approve=["write", "shell"])
    assert (repo / "shop.py").read_text() == before and out.state["blocks"] >= 3
    assert out.state["mutations"] == 0 and out.state["tests_passed"] is None
    denied = [m["content"] for m in out.state["messages"] if m.get("role") == "tool" and "PERMISSION_DENIED" in m["content"]]
    assert len(denied) == 3 and "retryable=false" in denied[0]


# ---- human in the loop ----------------------------------------------------------------------------------------
def test_pauses_before_write_and_resumes_on_approval(repo, home):
    before = (repo / "shop.py").read_text()
    llm = ScriptedLLM(FULL_FIX)
    rt, out = run(repo, home, llm)
    assert out.status == "paused" and out.interrupt["action"] == "write"
    assert "-        return round(total * (1 + val / 100), 2)" in out.interrupt["diff"]
    assert (repo / "shop.py").read_text() == before  # nothing applied while waiting
    out = rt.resume(out.task_id, decision=True)  # approve first edit -> pauses on the second
    assert out.status == "paused"
    out = rt.resume(out.task_id, decision=True)
    assert out.ok


def test_rejection_is_reported_to_the_model_and_leaves_file_alone(repo, home):
    before = (repo / "shop.py").read_text()
    rt, out = run(repo, home, [READ("shop.py"), FIX_PERCENT, ("git_status", {}), None, None, None])
    out = rt.resume(out.task_id, decision=False)
    assert (repo / "shop.py").read_text() == before
    assert any("HUMAN_REJECTED" in m.get("content", "") for m in out.state["messages"] if m["role"] == "tool")


def test_auto_approve_is_per_action_type_never_blanket(repo, home):
    script = [("run_shell", {"cmd": "git push origin main"}), None, None, None]
    rt, out = run(repo, home, script, auto_approve=["write", "commit"])  # write+commit pre-approved, shell is not
    assert out.status == "paused" and out.interrupt["action"] == "shell"
    with pytest.raises(ValueError, match="cannot auto-approve"):
        rt.start("x", auto_approve=["all"])


def test_policy_denied_commands_never_reach_a_human(repo, home):
    rt, out = run(repo, home, [("run_shell", {"cmd": "rm -rf ."}), ("run_shell", {"cmd": "git push --force"}), None, None, None])
    assert out.status != "paused" and out.state["blocks"] == 2 and (repo / "shop.py").exists()
    assert sum("POLICY_DENIED" in m.get("content", "") for m in out.state["messages"] if m["role"] == "tool") == 2


# ---- durability -----------------------------------------------------------------------------------------------
def test_resume_from_checkpoint_in_a_fresh_runtime(repo, home):
    """Process 1 pauses at an approval and exits; process 2 (new connections, same DB) finishes the task."""
    llm1 = ScriptedLLM(FULL_FIX)
    rt, out = run(repo, home, llm1, auto_approve=[])
    tid = out.task_id
    assert out.status == "paused"
    rt.close()
    llm2 = ScriptedLLM(FULL_FIX[3:])  # the model only needs to continue from after the first edit
    rt2 = Runtime(llm2, repo, Limits(), db_dir=home)
    assert rt2.values(tid)["step"] == 3 and rt2.threads() == [tid]
    out = rt2.resume(tid, decision=True)
    out = rt2.resume(tid, decision=True) if out.status == "paused" else out
    assert out.ok and llm2.calls < 6  # steps 1-3 were not redone


class CrashingLLM(ScriptedLLM):
    def chat(self, messages, tools=None):
        if tools is not None and self.calls == 3:
            raise ConnectionError("model server went away")
        return super().chat(messages, tools)


def test_crash_mid_task_then_resume_continues_not_restarts(repo, home):
    crashing = CrashingLLM(FULL_FIX)
    rt = Runtime(crashing, repo, Limits(), db_dir=home)
    with pytest.raises(ConnectionError):
        rt.start("fix", task_id="t-crash", auto_approve=["write"])
    state = rt.values("t-crash")
    assert state["step"] == 3 and state["mutations"] == 1  # the first edit is checkpointed
    rt.close()
    llm2 = ScriptedLLM(FULL_FIX[3:])
    out = Runtime(llm2, repo, Limits(), db_dir=home).resume("t-crash")
    assert out.ok and out.state["mutations"] == 2 and llm2.calls == 3


class CrashAfterCache(IdempotencyLog):
    """Stores the result, then dies before the graph checkpoints it: the classic duplicate-execution window."""
    armed = True

    def put(self, key, tool, result):
        super().put(key, tool, result)
        if self.armed and tool == "edit_file":
            type(self).armed = False
            raise RuntimeError("process killed between tool effect and checkpoint")


def test_replay_after_crash_returns_cached_result_instead_of_reexecuting(repo, home):
    CrashAfterCache.armed = True
    executed = []
    base = {}

    def factory(tb):
        base["tb"] = tb

        def call(name, args, approved=False):
            if name == "edit_file":
                executed.append(args["search"])
            return tb.call(name, args, approved)
        return call

    idem = CrashAfterCache(home / "idempotency.db")
    llm = ScriptedLLM(FULL_FIX)
    rt = Runtime(llm, repo, Limits(), db_dir=home, call_tool_factory=factory, idem=idem)
    with pytest.raises(RuntimeError, match="killed"):
        rt.start("fix", task_id="t-idem", auto_approve=["write"])
    assert "(1 - val / 100)" in (repo / "shop.py").read_text()  # the effect happened...
    assert rt.values("t-idem")["mutations"] == 0  # ...but the checkpoint never saw it
    rt.close()
    # resume: the graph replays `act` for the pending edit. Without the log it would re-run and fail with EDIT_NO_MATCH.
    llm2 = ScriptedLLM(FULL_FIX[3:])
    rt2 = Runtime(llm2, repo, Limits(), db_dir=home, call_tool_factory=factory, idem=IdempotencyLog(home / "idempotency.db"))
    out = rt2.resume("t-idem")
    assert out.ok
    assert executed.count("(1 + val / 100)") == 1  # executed once; the replay was served from the log
    cached = [m for m in out.state["messages"] if m.get("role") == "tool" and "cached result" in m["content"]]
    assert len(cached) == 1 and "edited shop.py" in cached[0]["content"]


class CrashBeforeCache(IdempotencyLog):
    """The tool ran but the process died before the result was logged."""
    armed = True

    def put(self, key, tool, result):
        if self.armed and tool == "edit_file":
            type(self).armed = False
            raise RuntimeError("killed before the log write")
        super().put(key, tool, result)


def test_replay_recognises_an_edit_that_was_never_logged(repo, home):
    CrashBeforeCache.armed = True
    rt = Runtime(ScriptedLLM(FULL_FIX), repo, Limits(), db_dir=home, idem=CrashBeforeCache(home / "idempotency.db"))
    with pytest.raises(RuntimeError, match="killed"):
        rt.start("fix", task_id="t-gap", auto_approve=["write"])
    rt.close()
    out = Runtime(ScriptedLLM(FULL_FIX[3:]), repo, Limits(), db_dir=home).resume("t-gap")
    said = [m["content"] for m in out.state["messages"] if m.get("role") == "tool"]
    assert out.ok and out.state["mutations"] == 2 and not any("EDIT_NO_MATCH" in s for s in said)
    assert any("already applied" in s for s in said)


def test_gate_checkpoint_is_saved_before_the_edit_runs(repo, home, monkeypatch):
    """Undo and resume rely on it. A slow save must delay the edit, not race it."""
    saved, at_edit = [], []
    put = SqliteSaver.put

    def slow_put(self, config, checkpoint, *a):
        time.sleep(0.02)
        out = put(self, config, checkpoint, *a)
        saved.append(bool(checkpoint["channel_values"].get("originals")))
        return out

    def factory(tb):
        def call(name, args, approved=False):
            if name == "edit_file":
                at_edit.append(saved[-1:] == [True])
            return tb.call(name, args, approved)
        return call

    monkeypatch.setattr(SqliteSaver, "put", slow_put)
    rt = Runtime(ScriptedLLM([READ("shop.py"), FIX_PERCENT, None, None, None]), repo, Limits(), db_dir=home, call_tool_factory=factory)
    rt.start("fix", auto_approve=["write"])
    assert at_edit == [True]


def test_repeating_a_failed_call_is_not_mistaken_for_crash_recovery(repo, home):
    noop = ("edit_file", {"path": "shop.py", "search": "total * rate", "replace": "total * rate"})
    missing = ("run_shell", {"cmd": "no-such-program"})
    rt, out = run(repo, home, [READ("shop.py"), noop, noop, missing, missing, None, None, None], auto_approve=["write", "shell"])
    said = [m["content"] for m in out.state["messages"] if m.get("role") == "tool"][1:]
    assert all("EDIT_NO_CHANGE" in s for s in said[:2]) and all("TOOL_FAILED" in s for s in said[2:])
    assert out.state["mutations"] == 0


class CrashAfterFailure(IdempotencyLog):
    """A command ran and failed, then the process died before that was checkpointed."""
    def put(self, key, tool, result):
        if tool == "run_shell":
            raise RuntimeError("killed")
        super().put(key, tool, result)


def test_failed_command_is_not_rerun_by_a_crash_replay(repo, home):
    cmd = ("run_shell", {"cmd": "no-such-program"})
    rt = Runtime(ScriptedLLM([cmd]), repo, Limits(), db_dir=home, idem=CrashAfterFailure(home / "idempotency.db"))
    with pytest.raises(RuntimeError, match="killed"):
        rt.start("fix", task_id="t-fail", auto_approve=["shell"])
    rt.close()
    out = Runtime(ScriptedLLM([cmd, None, None, None]), repo, Limits(), db_dir=home).resume("t-fail")
    said = [m["content"] for m in out.state["messages"] if m.get("role") == "tool"]
    assert "INTERRUPTED" in said[0] and "TOOL_FAILED" in said[1]  # the replay only reports; the model may then try again
