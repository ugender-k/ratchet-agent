from typer.testing import CliRunner

from conftest import FIX_PERCENT, FIX_TAX, READ, ScriptedLLM
from ratchet import cli


def test_resume_reuses_the_original_runs_settings(repo, home, monkeypatch):
    built = []

    def fake_runtime(repo, model, limits, via_mcp=False, planner=True, allow_test_edits=False, test_cmd=None, test_timeout=120,
                     sandbox_image=None):
        built.append((model, limits.max_steps, planner, allow_test_edits, test_cmd))
        llm = ScriptedLLM([READ("shop.py"), FIX_PERCENT, FIX_TAX, ("run_tests", {}), None][2 * (len(built) - 1):])
        return cli.Runtime(llm, repo, limits, planner=planner, allow_test_edits=allow_test_edits)

    monkeypatch.setenv("RATCHET_HOME", str(home))
    monkeypatch.delenv("RATCHET_MODEL", raising=False)
    monkeypatch.setattr(cli, "_runtime", fake_runtime)
    run = CliRunner().invoke(cli.app, ["run", "fix", "--repo", str(repo), "--model", "groq", "--max-steps", "2",
                                       "--no-planner", "--allow-test-edits", "--auto-approve", "write",
                                       "--test-cmd", "pytest -q"])
    task = run.output.split("task: ")[1].split()[0]
    CliRunner().invoke(cli.app, ["resume", task])
    assert built == [("groq", 2, False, True, "pytest -q")] * 2


def test_show_and_undo(repo, home, monkeypatch):
    monkeypatch.setenv("RATCHET_HOME", str(home))
    original = (repo / "shop.py").read_bytes()
    new = ("write_file", {"path": "new.py", "content": "y = 1\n"})
    llm = ScriptedLLM([READ("shop.py"), FIX_PERCENT, FIX_TAX, new, None])
    tid = cli.Runtime(llm, repo).start("fix", auto_approve=["write"]).task_id

    shown = CliRunner().invoke(cli.app, ["show", tid]).output
    assert "> edit_file" in shown and "edited shop.py" in shown

    (repo / "new.py").write_text("mine\n")  # edited by the user afterwards
    done = CliRunner().invoke(cli.app, ["undo", tid])
    assert done.exit_code == 1 and (repo / "shop.py").read_bytes() == original and (repo / "new.py").read_text() == "mine\n"
    assert CliRunner().invoke(cli.app, ["undo", tid, "--force"]).exit_code == 0 and not (repo / "new.py").exists()
