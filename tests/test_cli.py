from typer.testing import CliRunner

from conftest import FIX_PERCENT, FIX_TAX, READ, ScriptedLLM
from ratchet import cli


def test_resume_reuses_the_original_runs_settings(repo, home, monkeypatch):
    built = []

    def fake_runtime(repo, model, limits, via_mcp=False, planner=True, allow_test_edits=False, test_cmd=None, test_timeout=120):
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
