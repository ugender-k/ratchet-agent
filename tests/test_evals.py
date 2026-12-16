import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "evals"))
import run as evalrun  # noqa: E402
from tasks import TASKS  # noqa: E402


def test_task_set_shape():
    assert 15 <= len(TASKS) <= 20 and len({t["id"] for t in TASKS}) == len(TASKS)


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t["id"])
def test_bug_breaks_tests_and_clean_repo_passes(task, tmp_path):
    repo = evalrun.make_workdir(task, tmp_path)  # asserts: exactly-once swap and tests fail
    f = repo / task["file"]
    f.write_text((Path(evalrun.HERE) / "repos" / task["repo"] / task["file"]).read_text())
    assert evalrun.pytest_ok(repo)  # restoring the clean text fixes it: exactly one bug


def test_report_renders():
    rows = [{"id": "a", "repo": "r", "difficulty": "easy", "success": True, "reason": "ok", "turns": 4, "tokens": 100, "cost": 0.0, "seconds": 3.0, "blocks": 0},
            {"id": "b", "repo": "r", "difficulty": "hard", "success": False, "reason": "budget exhausted", "turns": 25, "tokens": 900, "cost": 0.0, "seconds": 30.0, "blocks": 1}]
    out = evalrun.report(rows, "m")
    assert "Success: 1/2 (50%)" in out and "| b | hard | FAIL |" in out and "difficulty: hard | 0/1" in out
