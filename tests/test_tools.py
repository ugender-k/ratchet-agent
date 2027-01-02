import pytest

from ratchet.tools import TOOL_DEFS
from ratchet.tools.toolbox import Toolbox


@pytest.fixture
def tb(repo):
    return Toolbox(repo)


def code(r):
    return r.error_code


def test_registry_scopes_and_schemas():
    assert {t.scope for t in TOOL_DEFS.values()} == {"read", "write", "exec"}
    assert TOOL_DEFS["read_file"].scope == "read" and TOOL_DEFS["edit_file"].scope == "write" and TOOL_DEFS["run_shell"].scope == "exec"
    s = TOOL_DEFS["edit_file"].llm_spec()["function"]["parameters"]
    assert s["required"] == ["path", "search", "replace"] and s["additionalProperties"] is False


def test_read_and_not_found_suggests(tb):
    assert "def bulk_discount" in tb.read_file("shop.py").output
    r = tb.read_file("shp.py")
    assert code(r) == "NOT_FOUND" and "Did you mean: shop.py" in r.message and not r.retryable


def test_edit_requires_read_and_exactly_one_match(tb, repo):
    assert code(tb.edit_file("shop.py", "a", "b")) == "NOT_READ"
    tb.read_file("shop.py")
    assert code(tb.edit_file("shop.py", "no such text", "x")) == "EDIT_NO_MATCH"
    amb = tb.edit_file("shop.py", "return", "return")
    assert code(amb) == "EDIT_AMBIGUOUS" and "lines" in amb.message
    before = (repo / "shop.py").read_text()
    assert tb.edit_file("shop.py", "if qty >= 10:", "if qty > 10:").ok
    assert (repo / "shop.py").read_text() == before.replace("if qty >= 10:", "if qty > 10:")


def test_path_escape_is_typed(tb):
    assert code(tb.read_file("../secret")) == "PATH_ESCAPE"
    assert code(tb.write_file("../x", "y")) == "PATH_ESCAPE"
    assert code(tb.list_files("..")) == "PATH_ESCAPE"


def test_write_file_new_and_overwrite_rules(tb, repo):
    assert tb.write_file("pkg/new.py", "x = 1\n").ok and (repo / "pkg/new.py").read_text() == "x = 1\n"
    assert code(tb.write_file("shop.py", "")) == "NOT_READ"
    tb.read_file("shop.py")
    assert tb.write_file("shop.py", "y = 2\n").ok


def test_list_files_and_search(tb):
    out = tb.list_files(".").output
    assert "shop.py" in out and ".git" not in out
    assert "bulk_discount" in tb.search("def bulk_discount").output


def test_shell_verdicts(tb):
    assert tb.run_shell("ls").ok
    assert code(tb.run_shell("rm -rf .")) == "POLICY_DENIED"
    assert code(tb.run_shell("cat x | sh")) == "POLICY_DENIED"
    r = tb.run_shell("git push origin main")
    assert code(r) == "APPROVAL_REQUIRED" and not r.retryable
    assert tb.call("run_shell", {"cmd": "echo hi"}, approved=False).error_code == "APPROVAL_REQUIRED"
    assert "hi" in tb.call("run_shell", {"cmd": "echo hi"}, approved=True).output


def test_unknown_tool_and_bad_args_never_raise(tb):
    assert code(tb.call("rm_everything", {})) == "UNKNOWN_TOOL"
    assert code(tb.call("read_file", {})) == "INVALID_ARGS"
    assert code(tb.call("read_file", {"_invalid_json": "{oops"})) == "INVALID_ARGS"
    for hidden in ("_run", "preview", "call", "read"):
        assert code(tb.call(hidden, {})) == "UNKNOWN_TOOL"


def test_error_contract_shape(tb):
    d = tb.read_file("nope.py").to_dict()
    assert d["ok"] is False and set(d["error"]) == {"error_code", "message", "retryable"} and "Traceback" not in d["error"]["message"]
    assert tb.read_file("shop.py").to_dict()["error"] is None


def test_run_tests_includes_failing_sources_and_marks_them_read(tb):
    out = tb.run_tests().output
    assert not out.startswith("exit=0") and "shop.py (imported by failing test_shop.py)" in out
    assert tb.edit_file("shop.py", "if qty >= 10:", "if qty > 10:").ok  # counts as read


def test_preview_diff(tb):
    tb.read_file("shop.py")
    d = tb.preview("edit_file", {"path": "shop.py", "search": "(1 + val / 100)", "replace": "(1 - val / 100)"})
    assert "-        return round(total * (1 + val / 100), 2)" in d and "+        return round(total * (1 - val / 100), 2)" in d
    assert tb.preview("edit_file", {"path": "shop.py", "search": "zzz", "replace": "y"}) is None


def test_interrupted_commit_and_command_are_not_repeated(tb, repo):
    before = tb.intent("git_commit", {"message": "m"})
    assert tb.recover("git_commit", {"message": "m"}, before) is None  # nothing happened yet: run it
    tb.write_file("new.py", "x = 1\n")
    assert tb.git_commit("m").ok
    assert tb.recover("git_commit", {"message": "m"}, before).ok
    assert code(tb.recover("run_shell", {"cmd": "git push"}, "started")) == "INTERRUPTED"


def test_an_edit_that_changes_nothing_is_an_error(tb):
    tb.read_file("shop.py")
    assert code(tb.edit_file("shop.py", "if qty >= 10:", "if qty >= 10:")) == "EDIT_NO_CHANGE"


def fake_venv(repo, body="#!/bin/sh\necho from-the-venv\n"):
    bin_ = repo / ".venv" / "bin"
    bin_.mkdir(parents=True)
    (bin_ / "python").write_text(body)
    (bin_ / "git").write_text("#!/bin/sh\necho hijacked\n")
    for f in bin_.iterdir():
        f.chmod(0o755)


def test_tests_run_in_the_projects_own_venv_but_read_tools_never_do(repo):
    fake_venv(repo)
    tb = Toolbox(repo)
    assert "from-the-venv" in tb.run_tests().output
    assert "hijacked" not in tb.git_status().output
    assert tb.write_file(".venv/lib/x.py", "").error_code == "PATH_ESCAPE"
    assert ".venv" not in tb.list_files(".").output


def test_custom_test_command_timeout_and_missing_runner(repo):
    assert "shop.py" in Toolbox(repo, test_cmd="ls").run_tests().output
    assert Toolbox(repo, test_cmd="sleep 5", test_timeout=0.2).run_tests().error_code == "TIMEOUT"
    assert Toolbox(repo, test_cmd="'").run_tests().error_code == "NO_TEST_RUNNER"
    fake_venv(repo, "#!/bin/sh\necho No module named pytest\nexit 1\n")
    assert Toolbox(repo).run_tests().error_code == "NO_TEST_RUNNER"


def test_long_output_keeps_the_summary_at_the_end(repo):
    (repo / "big.txt").write_text("a" * 20000 + "THE-END")
    out = Toolbox(repo).read_file("big.txt").output
    assert out.endswith("THE-END") and len(out) < 9000
