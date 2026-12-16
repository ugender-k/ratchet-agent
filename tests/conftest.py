import itertools
import shutil
import subprocess
from pathlib import Path

import pytest

from ratchet.config import ModelConfig
from ratchet.llm import Reply, ToolCall

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


def git_init(repo: Path) -> None:
    for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"]):
        subprocess.run(["git", *c], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path) -> Path:
    """Copy of the checked-in fixture project (two known bugs in shop.py), as a git repo."""
    dst = tmp_path / "repo"
    shutil.copytree(FIXTURE, dst, ignore=shutil.ignore_patterns("__pycache__"))
    git_init(dst)
    return dst


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "home"  # checkpoint + idempotency DBs


class ScriptedLLM:
    """Stands in for the model: planner calls (tools=None) get a fixed plan; coder calls pop the next scripted call.
    A script item is (tool_name, args) or None (= final answer). Token usage per call is configurable."""
    cfg = ModelConfig(model="scripted")

    def __init__(self, script, tokens: int = 10):
        self.script = iter(script)
        self.tokens = tokens
        self.calls = 0

    def chat(self, messages, tools=None):
        if tools is None:
            return Reply("1. run the tests\n2. read the failing module\n3. fix it", [], self.tokens, 0, 0.0, {"role": "assistant", "content": "plan"})
        self.calls += 1
        item = next(self.script)
        if item is None:
            return Reply("done: fixed", [], self.tokens, 0, 0.0, {"role": "assistant", "content": "done: fixed"})
        name, args = item
        cid = f"call_{self.calls}"
        raw = {"role": "assistant", "content": "", "tool_calls": [
            {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}]}
        return Reply("", [ToolCall(cid, name, args)], self.tokens, 0, 0.0, raw)


READ = lambda p: ("read_file", {"path": p})  # noqa: E731
FIX_PERCENT = ("edit_file", {"path": "shop.py", "search": "(1 + val / 100)", "replace": "(1 - val / 100)"})
FIX_TAX = ("edit_file", {"path": "shop.py", "search": "total * rate", "replace": "total * (1 + rate)"})
FULL_FIX = [("run_tests", {}), READ("shop.py"), FIX_PERCENT, FIX_TAX, ("run_tests", {}), None]


def forever(call=("git_status", {})):
    return itertools.repeat(call)
