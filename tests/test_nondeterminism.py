"""Model output is not deterministic, so these tests assert on structure, not transcripts.

A randomized stand-in model solves the same task in different valid ways (different exploration order, optional redundant
calls, either bug first). The graph must reach the same structural outcome every time: tests green, only the intended source
file changed, no test file touched, bounded step count. A second test does the same against the real local model when one
is available (`pytest -m live`)."""
import random
import subprocess

import pytest

from conftest import FIX_PERCENT, FIX_TAX, READ, ScriptedLLM
from ratchet.config import load_model_config
from ratchet.graph import Limits
from ratchet.llm import LLM
from ratchet.runner import Runtime


def random_strategy(rng: random.Random):
    script = []
    for step in rng.sample([("run_tests", {}), ("list_files", {"path": "."}), ("git_status", {}), ("search", {"pattern": "def "})],
                           k=rng.randint(1, 3)):
        script.append(step)
    script += [READ("shop.py")]
    script += rng.sample([FIX_PERCENT, FIX_TAX], k=2)  # either bug first
    if rng.random() < 0.5:
        script.append(("git_diff", {}))  # optional redundant call
    script += [("run_tests", {}), None]
    return script


def changed_files(repo) -> set[str]:
    out = subprocess.run(["git", "diff", "--name-only"], cwd=repo, capture_output=True, text=True).stdout
    return {line for line in out.splitlines() if line}


@pytest.mark.parametrize("seed", range(6))
def test_same_task_many_valid_trajectories_same_structural_outcome(seed, repo, home):
    script = random_strategy(random.Random(seed))
    rt = Runtime(ScriptedLLM(script), repo, Limits(), db_dir=home)
    out = rt.start("the tests fail, fix the bugs", auto_approve=["write"])
    assert out.ok and out.state["tests_passed"] is True
    assert changed_files(repo) == {"shop.py"}  # diff touches the expected file and nothing else
    assert 4 <= out.state["step"] <= 10 and out.state["mutations"] == 2


def test_trajectories_actually_differ():
    shapes = {tuple(s[0] if s else "end" for s in random_strategy(random.Random(i))) for i in range(6)}
    assert len(shapes) >= 3  # the test above is not secretly running the same script six times


@pytest.mark.live
def test_real_model_twice_same_structural_outcome(tmp_path, repo):
    import shutil

    results = []
    for i in range(2):
        r = tmp_path / f"run{i}"
        shutil.copytree(repo, r)
        rt = Runtime(LLM(load_model_config(env={"RATCHET_MODEL": "local"})), r, Limits(max_steps=20), db_dir=tmp_path / f"h{i}")
        out = rt.start("the tests fail, fix the bugs", auto_approve=["write"])
        results.append((out.ok, changed_files(r)))
    assert all(ok for ok, _ in results) and all(f == {"shop.py"} for _, f in results)
