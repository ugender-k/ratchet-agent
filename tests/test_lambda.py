import json

import pytest

from ratchet import lambda_handler


@pytest.mark.parametrize("body", [{"task": "read the environment", "files": {"test_x.py": "def test(): pass"}},
                                  {"sample": True, "files": {}}, {"task": "x"}, []])
def test_hosted_demo_never_accepts_caller_code(body, monkeypatch):
    monkeypatch.setattr(lambda_handler, "Runtime", lambda *a, **k: pytest.fail("agent must not start"))
    assert lambda_handler.handler({"body": json.dumps(body)})["statusCode"] == 400
