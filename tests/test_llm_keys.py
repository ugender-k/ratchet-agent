import types

import litellm
import pytest

from ratchet.config import ModelConfig
from ratchet.llm import LLM


def fake(calls, limited):
    def completion(**kw):
        calls.append(kw["api_key"])
        if kw["api_key"] in limited:
            raise litellm.RateLimitError("slow down", "groq", "m")
        msg = types.SimpleNamespace(tool_calls=None, content="hi", model=None, model_dump=lambda **_: {"role": "assistant", "content": "hi"})
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=types.SimpleNamespace(prompt_tokens=1, completion_tokens=1))
    return completion


def llm(monkeypatch, keys="a,b"):
    monkeypatch.setenv("RATCHET_API_KEYS", keys)
    monkeypatch.setattr(litellm, "completion_cost", lambda **_: 0.0)
    monkeypatch.setattr("time.sleep", lambda s: None)
    return LLM(ModelConfig(model="groq/x", api_base=None, temperature=0, max_tokens=10))


def test_calls_alternate_between_keys(monkeypatch):
    calls = []
    monkeypatch.setattr(litellm, "completion", fake(calls, set()))
    m = llm(monkeypatch)
    for _ in range(4):
        m.chat([{"role": "user", "content": "x"}])
    assert calls == ["a", "b", "a", "b"]


def test_rate_limited_key_falls_over_to_the_other(monkeypatch):
    calls = []
    monkeypatch.setattr(litellm, "completion", fake(calls, {"a"}))
    llm(monkeypatch).chat([{"role": "user", "content": "x"}])
    assert calls == ["a", "b"]


def test_all_keys_limited_raises(monkeypatch):
    monkeypatch.setattr(litellm, "completion", fake([], {"a", "b"}))
    with pytest.raises(litellm.RateLimitError):
        llm(monkeypatch).chat([{"role": "user", "content": "x"}])


def test_transient_errors_are_retried_with_backoff(monkeypatch):
    waits, calls = [], []

    def completion(**kw):
        calls.append(1)
        if len(calls) < 3:
            raise litellm.APIConnectionError("down", "groq", "m")
        return fake([], set())(api_key="a")

    monkeypatch.setattr(litellm, "completion", completion)
    m = llm(monkeypatch, keys="")
    monkeypatch.setattr("time.sleep", waits.append)
    assert m.chat([{"role": "user", "content": "x"}]).content == "hi" and waits == [2, 8]


def test_only_one_tool_call_is_kept_in_history(monkeypatch):
    def call(i):
        return types.SimpleNamespace(id=i, function=types.SimpleNamespace(name="git_status", arguments="{}"))

    raw = {"role": "assistant", "tool_calls": [{"id": "1"}, {"id": "2"}]}
    msg = types.SimpleNamespace(tool_calls=[call("1"), call("2")], content=None, model_dump=lambda **_: dict(raw))
    resp = types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=types.SimpleNamespace(prompt_tokens=1, completion_tokens=1))
    monkeypatch.setattr(litellm, "completion", lambda **_: resp)
    r = llm(monkeypatch, keys="").chat([{"role": "user", "content": "x"}])
    assert [c.id for c in r.tool_calls] == ["1"] and r.raw_message["tool_calls"] == [{"id": "1"}]
