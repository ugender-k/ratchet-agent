"""Tool implementations. Every tool returns a ToolResult; failures are typed errors, never raw exceptions/tracebacks."""
import ast
import difflib
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .. import safety, sandbox
from ..repomap import SKIP
from . import TOOL_DEFS

SHELL_TIMEOUT = 30
TEST_TIMEOUT = 120
VENVS = (".venv", "venv")
MAX_OUT = 8000


@dataclass
class ToolResult:
    ok: bool
    output: str = ""
    error_code: str = ""
    message: str = ""
    retryable: bool = False
    cached: bool = False

    @classmethod
    def fail(cls, code: str, message: str, retryable: bool = False) -> "ToolResult":
        return cls(False, "", code, message, retryable)

    def to_dict(self) -> dict:
        err = None if self.ok else {"error_code": self.error_code, "message": self.message, "retryable": self.retryable}
        return {"ok": self.ok, "output": self.output, "error": err}

    @classmethod
    def from_dict(cls, d: dict) -> "ToolResult":
        e = d.get("error") or {}
        return cls(d["ok"], d.get("output", ""), e.get("error_code", ""), e.get("message", ""), e.get("retryable", False))

    def text(self) -> str:  # what the model sees
        return self.output if self.ok else f"ERROR[{self.error_code}] {self.message} (retryable={str(self.retryable).lower()})"


def _clip(s: str) -> str:
    if len(s) <= MAX_OUT:
        return s
    half = MAX_OUT // 2  # keep both ends: test runners put the summary last
    return f"{s[:half]}\n...[truncated {len(s) - MAX_OUT} chars]...\n{s[-half:]}"


class Toolbox:
    def __init__(self, root: str | Path, allow_test_edits: bool = False, test_cmd: str | None = None,
                 test_timeout: float = TEST_TIMEOUT, sandbox_image: str | None = None):
        self.root = Path(root).resolve()
        git = self.root / ".git"
        # without a .git of its own at the root, sandboxed code could create one that host-side git would then obey
        if sandbox_image and not (git.exists() and git.resolve() == git):
            raise ValueError(f"the sandbox needs {self.root} to be the root of a git repo")
        self.sandbox_image = sandbox_image  # None: exec tools run on the host
        self.test_cmd, self.test_timeout = test_cmd, test_timeout
        # the project's own virtualenv, if it has one: that is where its dependencies are
        self.venv = next((self.root / v for v in VENVS if (self.root / v / "bin" / "python").exists()), None)
        self.allow_test_edits = allow_test_edits
        self.read: set[Path] = set()  # files the model has seen; edits/overwrites require a prior read
        self.written: set[Path] = set()  # files this task changed; the only ones git_commit takes
        self._home = tempfile.TemporaryDirectory(prefix="ratchet-home-")  # tools must not write caches into the repo

    # ---- dispatch -------------------------------------------------------------------------------------------
    def call(self, name: str, args: dict, approved: bool = False) -> ToolResult:
        if name not in TOOL_DEFS:
            return ToolResult.fail("UNKNOWN_TOOL", f"unknown tool {name!r}; available: {sorted(TOOL_DEFS)}")
        if "_invalid_json" in args:
            return ToolResult.fail("INVALID_ARGS", f"arguments were not valid JSON: {args['_invalid_json']}")
        extra = {"approved": approved} if name == "run_shell" else {}
        try:
            return getattr(self, name)(**args, **extra)
        except TypeError as e:
            return ToolResult.fail("INVALID_ARGS", f"bad arguments for {name}: {e}")

    def preview(self, name: str, args: dict) -> str | None:
        """Unified diff a write would produce (for approval), or None if the call would be rejected anyway."""
        try:
            if name in ("edit_file", "write_file"):
                p = self.resolve(args["path"])
                new = self._planned(name, args)
                if new is None or self._in_venv(p) or self._protected(p) or (p.is_file() and p not in self.read):
                    return None
                return _diff(args["path"], p.read_text() if p.is_file() else "", new)
            if name == "git_commit":
                return self.changes(self.written) or None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return None

    def _planned(self, name: str, args: dict) -> str | None:
        """The content a write would leave behind, or None if it would be rejected."""
        if name == "write_file":
            return args["content"]
        text = self.resolve(args["path"]).read_text()
        if not args["search"] or text.count(args["search"]) != 1:
            return None
        return text.replace(args["search"], args["replace"], 1)

    # ---- crash recovery -------------------------------------------------------------------------------------
    def intent(self, name: str, args: dict) -> str | None:
        """Fingerprint of the state this call should produce, recorded before it runs."""
        try:
            if name in ("edit_file", "write_file"):
                new = self._planned(name, args)
                return None if new is None else hashlib.sha256(new.encode()).hexdigest()
            if name == "git_commit":
                return self._git("rev-parse", "HEAD").strip()
            return "started" if name == "run_shell" else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def recover(self, name: str, args: dict, expect: str) -> ToolResult | None:
        """An earlier attempt died before logging its result. Return that result if the effect is there, else None."""
        try:
            if name in ("edit_file", "write_file"):
                p = self.resolve(args["path"])
                if hashlib.sha256(p.read_bytes()).hexdigest() == expect:
                    return ToolResult(True, f"already applied to {args['path']}")
            elif name == "git_commit":
                if self._git("log", "-1", "--format=%P%n%B").split("\n", 1) == [expect, f"{args['message'].strip()}\n\n"]:
                    return ToolResult(True, "already committed")
            elif name == "run_shell":
                return ToolResult.fail("INTERRUPTED", "this command was interrupted and may or may not have run; "
                                       "check its effect before running it again")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return None

    def changes(self, only: set[Path] | None = None) -> str:
        """Uncommitted diff. `only` limits it to those files; otherwise every tracked change plus the files we created."""
        if only is not None and not only:
            return ""
        paths = [str(p.relative_to(self.root)) for p in sorted(only or ())]
        diff = self._git("diff", "HEAD", "--", *paths) if self._git("rev-parse", "--verify", "-q", "HEAD") else self._git("diff")
        mine = [str(p.relative_to(self.root)) for p in sorted(self.written if only is None else only)]
        if mine:
            for rel in self._git("ls-files", "--others", "--exclude-standard", "--", *mine).splitlines():
                if not (self.root / rel).is_symlink():  # a link could point outside the repo
                    diff += _diff(rel, "", self.resolve(rel).read_text(errors="replace"))
        return diff

    # ---- helpers --------------------------------------------------------------------------------------------
    def resolve(self, path: str) -> Path:
        """The one place a model-supplied path becomes a real one. Raises ValueError outside the repo or inside .git."""
        p = (self.root / path).resolve()
        if not p.is_relative_to(self.root) or ".git" in (part.lower() for part in p.relative_to(self.root).parts):
            raise ValueError(path)
        return p

    def _in_venv(self, p: Path) -> bool:
        return bool(set(VENVS) & set(p.relative_to(self.root).parts))

    def _protected(self, p: Path) -> bool:
        """Tests and pytest config decide what "passing" means, so the agent may not rewrite them unless allowed."""
        rel = p.relative_to(self.root)
        name = rel.name.lower()
        return not self.allow_test_edits and (
            name in ("conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "setup.cfg", "tox.ini")
            or (name.startswith("test_") and name.endswith(".py"))
            or name.endswith("_test.py") or bool({"test", "tests"} & {d.lower() for d in rel.parts[:-1]}))

    def _env(self, project: bool = False) -> dict:
        env = {"PATH": os.environ.get("PATH", ""), "HOME": self._home.name, "LANG": "C.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1"}  # no secrets reach tools; no stale .pyc after a same-size edit in the same second
        if self.sandbox_image:  # every host-side git: no hook or fsmonitor may run a file the container could have written
            env.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0="/dev/null",
                       GIT_CONFIG_KEY_1="core.fsmonitor", GIT_CONFIG_VALUE_1="false")
        if project and self.venv:  # exec tools only: read tools must never run a binary that lives in the repo
            env.update(PATH=f"{self.venv / 'bin'}{os.pathsep}{env['PATH']}", VIRTUAL_ENV=str(self.venv))
        return env

    def _git(self, *args: str) -> str:
        """Unclipped git stdout, '' on failure."""
        try:
            r = subprocess.run(["git", *args], cwd=self.root, env=self._env(), capture_output=True, text=True,
                               errors="replace", timeout=SHELL_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return r.stdout if r.returncode == 0 else ""

    def _missing(self, path: str) -> ToolResult:
        names = [str(p.relative_to(self.root)) for p in self.root.rglob("*.py") if not SKIP & set(p.relative_to(self.root).parts)]
        near = difflib.get_close_matches(path, names, n=3)
        return ToolResult.fail("NOT_FOUND", f"no such file {path!r}." + (f" Did you mean: {', '.join(near)}?" if near else " Use list_files."))

    def _run(self, argv: list[str], timeout: float = SHELL_TIMEOUT, project: bool = False) -> ToolResult:
        container = None
        env: dict | None = self._env(project)
        if project and self.sandbox_image:  # the docker client keeps our environment; the container gets none of it
            (container, argv), env = sandbox.command(self.root, self.sandbox_image, argv), None
        try:
            r = subprocess.run(argv, cwd=self.root, env=env, capture_output=True, text=True,
                               errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            if container:
                sandbox.remove(container)
            return ToolResult.fail("TIMEOUT", f"timed out after {timeout:g}s", retryable=True)
        except OSError as e:
            return ToolResult.fail("TOOL_FAILED", str(e))
        if container and r.returncode == 125:  # docker itself failed: not a test result, and never retried on the host
            return ToolResult.fail("SANDBOX_UNAVAILABLE", r.stderr.strip()[:500])
        return ToolResult(True, _clip(f"exit={r.returncode}\n{r.stdout}{r.stderr}"))

    # ---- read tools -----------------------------------------------------------------------------------------
    def read_file(self, path: str) -> ToolResult:
        try:
            p = self.resolve(path)
        except ValueError:
            return ToolResult.fail("PATH_ESCAPE", f"path escapes the repo: {path}")
        if not p.is_file():
            return self._missing(path)
        try:
            text = p.read_text()
        except (OSError, UnicodeDecodeError) as e:
            return ToolResult.fail("TOOL_FAILED", f"cannot read {path}: {e}")
        self.read.add(p)
        return ToolResult(True, _clip(text))

    def list_files(self, path: str = ".") -> ToolResult:
        try:
            base = self.resolve(path)
        except ValueError:
            return ToolResult.fail("PATH_ESCAPE", f"path escapes the repo: {path}")
        if not base.is_dir():
            return ToolResult.fail("NOT_FOUND", f"not a directory: {path}")
        files = sorted(str(p.relative_to(self.root)) for p in base.rglob("*")
                       if p.is_file() and not SKIP & set(p.relative_to(self.root).parts))
        return ToolResult(True, _clip("\n".join(files)))

    def search(self, pattern: str) -> ToolResult:
        if rg := shutil.which("rg"):
            return self._run([rg, "-n", "--no-heading", "-e", pattern])
        return self._run(["grep", "-rnE", "--exclude-dir=.git", "-e", pattern, "."])

    def git_status(self) -> ToolResult:
        return self._run(["git", "status", "--short"])

    def git_diff(self) -> ToolResult:
        return self._run(["git", "diff"])

    # ---- write tools ----------------------------------------------------------------------------------------
    def write_file(self, path: str, content: str) -> ToolResult:
        try:
            p = self.resolve(path)
        except ValueError:
            return ToolResult.fail("PATH_ESCAPE", f"path escapes the repo: {path}")
        if self._in_venv(p):
            return ToolResult.fail("PATH_ESCAPE", f"installed packages are read-only: {path}")
        if self._protected(p):
            return _test_protected(path)
        if p.is_file() and p not in self.read:
            return ToolResult.fail("NOT_READ", f"read_file({path!r}) before overwriting it")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        except OSError as e:
            return ToolResult.fail("TOOL_FAILED", str(e))
        self.read.add(p)
        self.written.add(p)
        return ToolResult(True, f"wrote {path} ({len(content)} chars)")

    def edit_file(self, path: str, search: str, replace: str) -> ToolResult:
        try:
            p = self.resolve(path)
        except ValueError:
            return ToolResult.fail("PATH_ESCAPE", f"path escapes the repo: {path}")
        if not p.is_file():
            return self._missing(path)
        if self._in_venv(p):
            return ToolResult.fail("PATH_ESCAPE", f"installed packages are read-only: {path}")
        if self._protected(p):
            return _test_protected(path)
        if p not in self.read:
            return ToolResult.fail("NOT_READ", f"read_file({path!r}) before editing it")
        try:
            text = p.read_text()
        except (OSError, UnicodeDecodeError) as e:
            return ToolResult.fail("TOOL_FAILED", str(e))
        n = text.count(search) if search else 0
        if n == 0:
            return ToolResult.fail("EDIT_NO_MATCH", "`search` matched 0 times (must be exactly 1). Re-read the file and use exact text.")
        if n > 1:
            at = [text.count("\n", 0, m.start()) + 1 for m in re.finditer(re.escape(search), text)]
            return ToolResult.fail("EDIT_AMBIGUOUS", f"`search` matched {n} times (must be exactly 1), at lines {at}: "
                                   "include neighbouring lines to make it unique.")
        new = text.replace(search, replace, 1)
        if new == text:
            return ToolResult.fail("EDIT_NO_CHANGE", "`replace` is identical to `search`, so nothing changed. "
                                   "Write a different line, or re-read the file and look for the cause elsewhere.")
        p.write_text(new)
        self.written.add(p)
        return ToolResult(True, f"edited {path}")

    def git_commit(self, message: str) -> ToolResult:
        paths = [str(p.relative_to(self.root)) for p in sorted(self.written) if p.is_file()]
        if not paths:
            return ToolResult.fail("NOTHING_TO_COMMIT", "this task has not changed any file")
        add = self._run(["git", "add", "--", *paths])
        if not add.ok:
            return add
        r = self._run(["git", "-c", "user.name=ratchet", "-c", "user.email=ratchet@localhost", "commit", "-m", message, "--", *paths])
        return r if not r.ok or r.output.startswith("exit=0") else ToolResult.fail("TOOL_FAILED", r.output)

    # ---- exec tools -----------------------------------------------------------------------------------------
    def run_shell(self, cmd: str, approved: bool = False) -> ToolResult:
        verdict, why = safety.classify(cmd)
        if verdict == "deny":
            return ToolResult.fail("POLICY_DENIED", f"{why}. Command not run: {cmd!r}")
        if verdict == "ask" and not approved:
            return ToolResult.fail("APPROVAL_REQUIRED", f"{why}; needs human approval. Command not run: {cmd!r}")
        return self._run(shlex.split(cmd), project=True)  # shell=False: operators are inert even if the policy missed one

    def run_tests(self) -> ToolResult:
        python = str(self.venv / "bin" / "python") if self.venv else sys.executable
        if self.sandbox_image:
            python = "python"  # the image's: host interpreters do not run there
        try:
            argv = shlex.split(self.test_cmd) if self.test_cmd else [
                python, "-m", "pytest", "-x", "-q", "--no-header", "-p", "no:cacheprovider"]
            r = self._run(argv, timeout=self.test_timeout, project=True)
        except (ValueError, IndexError):
            return ToolResult.fail("NO_TEST_RUNNER", f"cannot parse the test command {self.test_cmd!r}")
        if r.ok and "No module named pytest" in r.output:
            return ToolResult.fail("NO_TEST_RUNNER", f"pytest is not installed for {python}"
                                   + (f" in image {self.sandbox_image}" if self.sandbox_image else "") + "; install it or pass --test-cmd")
        if r.ok and not r.output.startswith("exit=0"):
            r.output += self._failing_sources(r.output)
        return r

    def _failing_sources(self, out: str) -> str:
        """Append local modules imported by failing test files so the model sees the code under test."""
        extra, seen = [], set()
        for f in dict.fromkeys(re.findall(r"^(?:FAILED|ERROR) (\S+?\.py)", out, re.M)):
            try:
                tree = ast.parse(self.resolve(f).read_text())
            except (OSError, ValueError, SyntaxError):
                continue
            mods = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
            mods += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module and not n.level]
            for m in mods:
                for cand in (f"{m.replace('.', '/')}.py", f"{m.replace('.', '/')}/__init__.py"):
                    try:
                        p = self.resolve(cand)  # a link must not lead outside the repo
                    except ValueError:
                        continue
                    if p.is_file() and p not in seen and not Path(cand).name.startswith("test_"):
                        seen.add(p)
                        self.read.add(p)
                        extra.append(f"--- {cand} (imported by failing {f}) ---\n{p.read_text()}")
        return _clip("\n\n" + "\n".join(extra)) if extra else ""


def _test_protected(path: str) -> ToolResult:
    return ToolResult.fail("TEST_PROTECTED", f"{path!r} is a test or pytest config file; fix the source code instead")


def _diff(path: str, old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{path}", f"b/{path}"))
