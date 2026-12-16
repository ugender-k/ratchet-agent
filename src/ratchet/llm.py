"""Thin litellm wrapper: one call -> normalized Reply (text, <=1 tool call, usage, cost)."""
import json
import os
from dataclasses import dataclass, field

from .config import ModelConfig


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Reply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0  # USD, from litellm; 0.0 for unpriced (e.g. local) models
    raw_message: dict = field(default_factory=dict)  # append to history as-is


def _call_from_text(text: str | None, names: set[str]) -> list[ToolCall]:
    try:
        d = json.loads((text or "").strip().removeprefix("```json").removesuffix("```"))
        if d["name"] in names and isinstance(d.get("arguments", {}), dict):
            return [ToolCall("text-call", d["name"], d.get("arguments", {}))]
    except (ValueError, KeyError, TypeError):
        pass
    return []


class LLM:
    def __init__(self, cfg: ModelConfig):
        self.cfg = cfg
        # RATCHET_API_KEYS="k1,k2": calls alternate between keys, and a rate-limited call is retried once on each other key.
        # Only useful when the keys belong to separate provider accounts (limits are per account, not per key).
        self.keys = [k.strip() for k in os.environ.get("RATCHET_API_KEYS", "").split(",") if k.strip()]
        self._turn = 0

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> Reply:
        import litellm  # lazy: ~2s import, and the MCP server / tests never need it

        kw = dict(model=self.cfg.model, messages=messages,
                  temperature=self.cfg.temperature, max_tokens=self.cfg.max_tokens)
        if self.cfg.api_base:
            kw["api_base"] = self.cfg.api_base
        if tools:
            kw.update(tools=tools, tool_choice="auto", parallel_tool_calls=False)
        # drop_params: providers that reject e.g. parallel_tool_calls ignore it instead of erroring
        if not self.keys:
            resp = litellm.completion(drop_params=True, **kw)
        else:
            order = [self.keys[(self._turn + i) % len(self.keys)] for i in range(len(self.keys))]
            self._turn += 1
            for i, key in enumerate(order):
                try:
                    resp = litellm.completion(drop_params=True, api_key=key, num_retries=0, **kw)
                    break
                except litellm.RateLimitError:
                    if i == len(order) - 1:
                        raise
        msg = resp.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_invalid_json": tc.function.arguments}  # let the loop report it to the model
            calls.append(ToolCall(tc.id, tc.function.name, args))
        if not calls and tools:  # small local models often emit the call as JSON text
            calls = _call_from_text(msg.content, {t["function"]["name"] for t in tools})
        try:
            cost = litellm.completion_cost(completion_response=resp) or 0.0
        except Exception:  # unmapped model (local) -> no price
            cost = 0.0
        u = resp.usage
        return Reply("" if calls and not msg.tool_calls else (msg.content or ""), calls[:1], u.prompt_tokens, u.completion_tokens, cost,
                     msg.model_dump(exclude_none=True))
