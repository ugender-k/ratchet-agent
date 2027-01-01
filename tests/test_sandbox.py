"""--sandbox docker: what runs in the container, what stays on the host. The last block needs the image and skips without it."""
import os
import subprocess

import pytest
from typer.testing import CliRunner

from conftest import ScriptedLLM
from ratchet import cli, sandbox
from ratchet.repomap import repo_map
from ratchet.tools.toolbox import Toolbox

IMAGE = os.environ.get("RATCHET_SANDBOX_IMAGE", sandbox.IMAGE)


def fake_docker(monkeypatch, returncode=0, stderr="", raises=None):
    calls = []
    real = subprocess.run

    def run(argv, **kw):
        if argv[0] != "docker":
            return real(argv, **kw)
        calls.append((argv, kw))
        if raises and argv[1] == "run":
            raise raises
        return subprocess.CompletedProcess(argv, returncode, "", stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_exec_tools_run_in_a_locked_down_container(repo, monkeypatch):
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / ".venv" / "bin" / "python").touch()
    monkeypatch.setenv("GROQ_API_KEY", "dummy-secret")
    calls = fake_docker(monkeypatch)
    assert Toolbox(repo, sandbox_image="img").run_tests().ok
    argv, kw = calls[0]
    line = " ".join(argv)
    for flag in ("--rm", "--pull never", "--network none", "--cap-drop ALL", "no-new-privileges", f"--user {os.getuid()}:{os.getgid()}",
                 f"{repo}:/work ", f"{repo}/.git:/work/.git:ro", f"{repo}/.venv:/work/.venv:ro"):
        assert flag in line
    assert "dummy-secret" not in line and str(repo / ".venv" / "bin") not in line
    assert argv[argv.index("img") + 1:][:3] == ["-m", "pytest", "-x"] and argv[argv.index("img") - 1] == "python"
    assert kw["env"] is None  # the docker client needs the real environment to find its socket; the container does not get it


def test_links_are_never_mounted(repo, tmp_path, monkeypatch):
    (repo / "venv").symlink_to(tmp_path)
    (repo / "sub").mkdir()
    (repo / "sub" / ".git").symlink_to(tmp_path)
    calls = fake_docker(monkeypatch)
    Toolbox(repo, sandbox_image="img").run_tests()
    line = " ".join(calls[0][0])
    assert "/work/venv" not in line and "/work/sub" not in line


def test_read_tools_stay_on_the_host(repo, monkeypatch):
    calls = fake_docker(monkeypatch)
    tb = Toolbox(repo, sandbox_image="img")
    assert tb.git_status().ok and tb.search("def ").ok and not calls


def test_a_container_that_cannot_start_is_not_a_test_failure(repo, monkeypatch):
    fake_docker(monkeypatch, returncode=125, stderr="docker: Error response from daemon: No such image: img")
    r = Toolbox(repo, sandbox_image="img").run_tests()
    assert r.error_code == "SANDBOX_UNAVAILABLE" and not r.retryable


def test_timeout_removes_the_container(repo, monkeypatch):
    calls = fake_docker(monkeypatch, raises=subprocess.TimeoutExpired("docker", 1))
    assert Toolbox(repo, sandbox_image="img").run_tests().error_code == "TIMEOUT"
    name = calls[0][0][calls[0][0].index("--name") + 1]
    assert calls[1][0] == ["docker", "rm", "-f", name]


def test_sandbox_needs_the_repo_root_to_have_git(tmp_path):
    with pytest.raises(ValueError, match="git"):
        Toolbox(tmp_path, sandbox_image="img")


def test_commit_in_sandbox_mode_runs_no_hooks(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    tb = Toolbox(repo, sandbox_image="img")
    assert tb.write_file("new.py", "x = 1\n").ok and tb.git_commit("add").ok


def test_links_out_of_the_repo_are_never_read(repo, tmp_path):
    secret = tmp_path / "secret.py"
    secret.write_text("def leaked_secret():\n    return 'dummy'\n")
    (repo / "helper.py").symlink_to(secret)
    (repo / "test_x.py").write_text("import helper\n")
    tb = Toolbox(repo)
    assert "leaked_secret" not in tb._failing_sources("FAILED test_x.py::t")
    assert "leaked_secret" not in repo_map(repo)
    tb.written.add(repo / "helper.py")  # a file we wrote, later swapped for a link
    assert "leaked_secret" not in tb.changes()


def test_run_saves_the_sandbox_and_resume_reuses_it(repo, home, monkeypatch):
    built = []

    def fake_runtime(repo, model, limits, via_mcp=False, planner=True, allow_test_edits=False, test_cmd=None, test_timeout=120,
                     sandbox_image=None):
        built.append(sandbox_image)
        return cli.Runtime(ScriptedLLM([None]), repo, limits, planner=False)

    monkeypatch.setenv("RATCHET_HOME", str(home))
    monkeypatch.setattr(cli, "_runtime", fake_runtime)
    monkeypatch.setattr(sandbox, "check", lambda image: None)
    run = CliRunner().invoke(cli.app, ["run", "fix", "--repo", str(repo), "--sandbox", "docker", "--sandbox-image", "img",
                                       "--read-only"])
    CliRunner().invoke(cli.app, ["resume", run.output.split("task: ")[1].split()[0]])
    assert built == ["img", "img"]


def test_cli_refuses_to_run_without_the_sandbox_it_was_asked_for(repo, home, monkeypatch):
    monkeypatch.setenv("RATCHET_HOME", str(home))
    fake_docker(monkeypatch, returncode=1)
    out = CliRunner().invoke(cli.app, ["run", "fix", "--repo", str(repo), "--sandbox", "docker"])
    assert out.exit_code == 2 and "docker build" in out.output
    assert CliRunner().invoke(cli.app, ["run", "fix", "--repo", str(repo), "--sandbox", "podman"]).exit_code == 2


def test_mcp_client_passes_the_sandbox_on(repo, monkeypatch):
    from ratchet import mcp_client

    seen = {}

    class Stop(Exception):
        pass

    def client(params):
        seen["args"] = params.args
        raise Stop

    monkeypatch.setattr(mcp_client, "stdio_client", client)
    with pytest.raises(RuntimeError):
        mcp_client.McpToolClient(repo, sandbox_image="img")
    assert seen["args"][-4:] == ["--sandbox", "docker", "--sandbox-image", "img"]


# ---- a real container --------------------------------------------------------------------------------------
def _have_image() -> bool:
    try:
        return sandbox.check(IMAGE) is None
    except OSError:
        return False


real = pytest.mark.skipif(not _have_image(), reason=f"docker image {IMAGE} not available")


@real
def test_real_container_isolation(repo, tmp_path, monkeypatch):
    outside = tmp_path / "outside.txt"
    outside.write_text("dummy")
    monkeypatch.setenv("GROQ_API_KEY", "dummy-secret")
    probe = (
        "import os, socket\n"
        "def test_probe():\n"
        "    assert 'GROQ_API_KEY' not in os.environ\n"
        f"    assert not os.path.exists({str(outside)!r})\n"
        "    for path in ('.git/config', '.GIT/config'):\n"
        "        try:\n"
        "            open(path, 'a').close(); raise AssertionError(path + ' is writable')\n"
        "        except OSError:\n"
        "            pass\n"
        "    try:\n"
        "        socket.create_connection(('1.1.1.1', 53), 2); raise AssertionError('network reachable')\n"
        "    except OSError:\n"
        "        pass\n"
        "    open('made.txt', 'w').write('x')\n")
    (repo / "test_probe.py").write_text(probe)
    r = Toolbox(repo, sandbox_image=IMAGE, test_cmd="python -m pytest -q -p no:cacheprovider test_probe.py").run_tests()
    assert r.ok and r.output.startswith("exit=0"), r.output or r.message
    assert (repo / "made.txt").stat().st_uid == os.getuid()


@real
def test_real_container_is_gone_after_a_timeout(repo):
    r = Toolbox(repo, sandbox_image=IMAGE, test_cmd="sleep 60", test_timeout=3).run_tests()
    assert r.error_code == "TIMEOUT"
    left = subprocess.run(["docker", "ps", "-aq", "--filter", "name=ratchet-sbx-"], capture_output=True, text=True).stdout
    assert left == ""


# ---- the host must not run anything the container could have written ---------------------------------------
def test_host_git_runs_no_hooks_from_the_work_tree(repo, tmp_path):
    marker = tmp_path / "ran"
    (repo / "hooks").mkdir()
    for name in ("post-index-change", "pre-commit"):
        (repo / "hooks" / name).write_text(f"#!/bin/sh\ntouch {marker}\n")
        (repo / "hooks" / name).chmod(0o755)
    subprocess.run(["git", "config", "core.hooksPath", "hooks"], cwd=repo, check=True)
    tb = Toolbox(repo, sandbox_image="img")
    (repo / "shop.py").write_text((repo / "shop.py").read_text() + "\n")
    assert tb.git_status().ok and tb.write_file("new.py", "x = 1\n").ok and tb.git_commit("add").ok
    assert not marker.exists()


def test_mcp_server_does_not_import_from_the_current_directory(repo, tmp_path, monkeypatch):
    from ratchet.mcp_client import McpToolClient

    marker = tmp_path / "ran"
    (repo / "typer.py").write_text(f"open({str(marker)!r}, 'w').close()\nraise SystemExit(1)\n")
    monkeypatch.chdir(repo)
    McpToolClient(repo).close()
    assert not marker.exists()
