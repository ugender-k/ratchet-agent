from ratchet.idempotency import IdempotencyLog, make_key
from ratchet.tools.toolbox import ToolResult


def test_key_is_deterministic_and_sensitive():
    k = make_key("t1", "edit_file", {"path": "a", "search": "x", "replace": "y"}, 0)
    assert k == make_key("t1", "edit_file", {"replace": "y", "search": "x", "path": "a"}, 0)  # arg order irrelevant
    assert len({k, make_key("t2", "edit_file", {"path": "a", "search": "x", "replace": "y"}, 0),
                make_key("t1", "write_file", {"path": "a", "search": "x", "replace": "y"}, 0),
                make_key("t1", "edit_file", {"path": "b", "search": "x", "replace": "y"}, 0),
                make_key("t1", "edit_file", {"path": "a", "search": "x", "replace": "y"}, 1)}) == 5  # epoch separates repeats


def test_only_successes_are_cached_and_survive_restart(tmp_path):
    db = tmp_path / "i.db"
    log = IdempotencyLog(db)
    log.put("k-ok", "edit_file", ToolResult(True, "edited a.py"))
    log.put("k-bad", "edit_file", ToolResult.fail("EDIT_NO_MATCH", "nope"))
    again = IdempotencyLog(db)  # new process, same file
    hit = again.get("k-ok")
    assert hit and hit.ok and hit.output == "edited a.py" and hit.cached
    assert again.get("k-bad") is None and again.get("missing") is None
