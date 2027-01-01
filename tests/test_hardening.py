"""Regression tests for holes found by audit: each of these behaviours was once possible."""
import subprocess

import pytest

from conftest import FIX_PERCENT, READ, ScriptedLLM
from ratchet.graph import Limits
from ratchet.runner import Runtime
from ratchet.safety import classify
from ratchet.tools.toolbox import Toolbox


def run(repo, home, script, **kw):
    rt = Runtime(ScriptedLLM(script), repo, Limits(), db_dir=home)
    return rt.start("task", **kw)


def git(repo, *args) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.mark.parametrize("path", ["x/../shop.py", "./x/../shop.py"])
def test_dotdot_path_still_needs_write_approval(repo, home, path):
    before = (repo / "shop.py").read_text()
    edit = ("edit_file", {**FIX_PERCENT[1], "path": path})
    out = run(repo, home, [READ("shop.py"), edit, None, None, None])
    assert out.status == "paused" and out.interrupt["action"] == "write"
    assert (repo / "shop.py").read_text() == before


def test_creating_an_empty_file_needs_approval(repo, home):
    out = run(repo, home, [("write_file", {"path": "empty.py", "content": ""}), None, None, None])
    assert out.status == "paused" and not (repo / "empty.py").exists()


@pytest.mark.parametrize("path", [".git/hooks/pre-commit", ".GIT/config", "a/../.git/hooks/x"])
def test_git_directory_is_not_writable(repo, path):
    assert Toolbox(repo).write_file(path, "x").error_code == "PATH_ESCAPE"


@pytest.mark.parametrize("cmd", ['cat "/etc/passwd"', "ls ..", 'grep -r KEY "/Users"', 'git diff --no-index "/etc/hosts" a',
                                 "git log --output=/tmp/x", 'grep "-f/etc/passwd" a', 'cat "~/.ssh/id_rsa"'])
def test_quoted_and_dotdot_paths_are_denied(cmd):
    assert classify(cmd)[0] == "deny", cmd


@pytest.mark.parametrize("cmd", ["git commit -m x", "git add -A", "git branch -D main", "git branch new", "pip install requests",
                                 "git log --output=x", "git diff --output x"])
def test_mutating_or_networked_commands_ask(cmd):
    assert classify(cmd)[0] == "ask", cmd


def test_shell_git_commit_needs_the_commit_class(repo, home):
    out = run(repo, home, [("run_shell", {"cmd": "git commit -m x"}), None, None, None], auto_approve=["shell"])
    assert out.status == "paused" and out.interrupt["action"] == "commit"


@pytest.mark.parametrize("path", ["test_shop.py", "conftest.py", "tests/helper.py", "pkg/thing_test.py", "pytest.ini", ".pytest.ini", "pytest.toml",
                                  "pyproject.toml", "setup.cfg"])
def test_test_files_are_protected(repo, path):
    assert Toolbox(repo).write_file(path, "x = 1\n").error_code == "TEST_PROTECTED"
    assert Toolbox(repo, allow_test_edits=True).write_file("conftest.py", "").ok


def test_read_only_task_never_executes_repo_code(repo, home):
    (repo / "conftest.py").write_text("open('ran', 'w').write('1')\n")
    out = run(repo, home, [None], scopes=["read"])
    assert not (repo / "ran").exists()
    assert out.status == "done" and out.ok and out.state["tests_passed"] is None


def test_commit_takes_only_the_agents_files(repo, home):
    (repo / ".env").write_text("SECRET=1\n")
    (repo / "notes.txt").write_text("mine\n")
    script = [("write_file", {"path": "new.py", "content": "y = 1\n"}), ("git_commit", {"message": "add"}), None, None, None]
    out = run(repo, home, script, auto_approve=["write"])
    assert out.status == "paused" and "+y = 1" in out.interrupt["diff"] and "SECRET" not in out.interrupt["diff"]
    Runtime(ScriptedLLM([None, None, None]), repo, Limits(), db_dir=home).resume(out.task_id, decision=True)
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["new.py"]
    assert ".env" in git(repo, "status", "--short")


def test_new_files_appear_in_the_final_diff(repo, home):
    out = run(repo, home, [("write_file", {"path": "new.py", "content": "y = 1\n"}), None, None, None], auto_approve=["write"])
    assert "+y = 1" in out.state["final_diff"]


def test_tools_do_not_use_the_repo_as_home(repo):
    r = Toolbox(repo).run_shell("printenv HOME", approved=True)
    assert r.ok and str(repo) not in r.output
