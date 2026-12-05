"""Transport to Anthropic's Messages API with the official SDK (ADR 0024).

The rest of the environment speaks the chat-completions shape (system/user/assistant/tool messages, tool calls as
`{id, type: function, function: {name, arguments}}`); this module translates both ways:

- system messages become the `system` parameter; the tool results of one round become ONE user message of
  `tool_result` blocks (splitting them would teach the model to stop calling tools in parallel);
- an assistant tool round is sent back with the content blocks Anthropic returned (`provider_content`: thinking and
  `tool_use` blocks unchanged — current models check that their thinking was not edited);
- `reasoning` becomes `output_config.effort` (thinking is always on for current Claude models; "off" = lowest
  effort); no `temperature` (current models reject sampling parameters);
- JSON mode has no Anthropic flag: the system prompt asks for a single JSON object (our prompts already do, and the
  client's JSON repair catches the rest);
- the stable system prompt is cached (`cache_control`), which makes repeated agent steps cheaper.

The SDK retries 408/409/429/5xx and connection errors itself; what is left becomes an `LLMError` the developer can
read. A refusal is an error too (`stop_reason: refusal`), never an empty answer.
"""

# implements: NFR-03, ENV-05

import json

from .transport import BudgetExhausted, Completion, LLMError

JSON_ONLY = "Answer with a single JSON object only: no prose before or after it, no code fences."
EFFORT = {"off": "low", "low": "low", "medium": "medium", "high": "high"}


def _anthropic():
    import anthropic  # imported lazily: OpenRouter-only setups and the tests need no SDK import
    return anthropic


class AnthropicTransport:
    supports_tools = True

    # 32k output (ADR 0029): a whole module, or a repair's final answer, fits. The SDK refuses a non-streamed request
    # it expects to run over 10 minutes unless the timeout is set explicitly — so it is (one call, at most 15 min).
    def __init__(self, api_key: str, client=None, max_tokens: int = 32000, retries: int = 3, timeout: float = 900.0):
        self._client = client or _anthropic().Anthropic(api_key=api_key, max_retries=retries)
        self._max_tokens, self._timeout = max_tokens, timeout

    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool,
                 reasoning: str | None = None, tools: list[dict] | None = None) -> Completion:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system" and m.get("content"))
        if json_mode:
            system = (system + "\n\n" + JSON_ONLY).strip()
        kwargs: dict = {"model": model, "max_tokens": self._max_tokens, "messages": to_anthropic(messages),
                        "cache_control": {"type": "ephemeral"}}
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                                "input_schema": t["function"].get("parameters") or {"type": "object"}}
                               for t in tools if t.get("type") == "function"]
        if reasoning in EFFORT:
            kwargs["output_config"] = {"effort": EFFORT[reasoning]}
        try:
            r = self._client.messages.create(**kwargs, timeout=self._timeout)
        except Exception as e:  # map the SDK's typed errors to ours, without the key
            raise _error(e) from None
        if r.stop_reason == "refusal":
            d = getattr(r, "stop_details", None)
            raise LLMError(f"the model declined the request (refusal{': ' + d.category if d and d.category else ''})")
        text = "".join(b.text for b in r.content if b.type == "text")
        calls = [{"id": b.id, "type": "function", "function": {"name": b.name, "arguments": json.dumps(b.input)}}
                 for b in r.content if b.type == "tool_use"]
        u = r.usage
        prompt = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) + \
            (getattr(u, "cache_read_input_tokens", 0) or 0)
        return Completion(text=text, prompt_tokens=prompt, completion_tokens=u.output_tokens or 0, tool_calls=calls,
                          cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                          provider_content=[b.to_dict() for b in r.content] if tools else None)


def to_anthropic(messages: list[dict]) -> list[dict]:
    """Chat-completions messages (without system) as Anthropic messages."""
    out: list[dict] = []
    for m in messages:
        role = m["role"]
        if role == "system":
            continue
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id", ""),
                     "content": m.get("content") or "(no output)"}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and \
                    all(b.get("type") == "tool_result" for b in out[-1]["content"]):
                out[-1]["content"].append(block)  # all results of one round in one user message
            else:
                out.append({"role": "user", "content": [block]})
        elif role == "assistant":
            if m.get("provider_content"):  # an empty text block is refused with a 400 (live run 2026-12-03)
                kept = [b for b in m["provider_content"] if b.get("type") != "text" or (b.get("text") or "").strip()]
                out.append({"role": "assistant", "content": kept or [{"type": "text", "text": "(no answer)"}]})
                continue
            blocks: list[dict] = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            for c in m.get("tool_calls") or []:
                blocks.append({"type": "tool_use", "id": c["id"], "name": c["function"]["name"],
                               "input": json.loads(c["function"].get("arguments") or "{}")})
            out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(no answer)"}]})
        else:
            out.append({"role": "user", "content": m.get("content") or "(empty)"})
    return out


def _error(e: Exception) -> LLMError:
    a = _anthropic()
    if isinstance(e, a.AuthenticationError):
        return LLMError("Anthropic rejected the API key (401) — check ANTHROPIC_API_KEY")
    if isinstance(e, a.APIStatusError):
        message = str(getattr(e, "message", "") or e)[:300]
        if "credit balance" in message.lower() or e.status_code == 402:
            return BudgetExhausted(f"Anthropic credit used up: {message}")
        return LLMError(f"LLM provider error {e.status_code}: {message}")
    if isinstance(e, a.APIConnectionError):
        return LLMError(f"cannot reach Anthropic: {type(e).__name__}")
    return LLMError(f"Anthropic call failed: {type(e).__name__}")
