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
