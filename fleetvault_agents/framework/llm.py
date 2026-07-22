"""Anthropic wrapper: complete(system, messages, schema=None).

- Global guardrails are injected into every system prompt.
- With `schema`, the model is forced through a tool call and the payload is
  validated (required keys) with one retry — never free-text -> action.
- Every call is metered into the audit log (model + tokens) and refused once
  DAILY_TOKEN_BUDGET is exhausted.
- No key / no SDK -> LLMUnavailable. Callers degrade to their deterministic
  fallback (fail closed, never guess).
"""

from __future__ import annotations

import json
from typing import List, Optional

from .. import config
from . import audit

GLOBAL_GUARDRAILS = """
Non-negotiable rules for every FleetVault agent:
- Never fabricate a customer's or prospect's data. If a number is not in the
  provided context, say so or return an escalation — do not invent it.
- Numbers cited to prospects come only from the provided context (the audited
  per-truck leak rate and the prospect's own fleet size).
- Brand voice: plain-spoken, specific, no hype, no exclamation marks. We sell
  arithmetic, not adrenaline. Plain text email only.
- Cold email compliance: keep the unsubscribe/signature block intact, never
  use a deceptive subject line.
- If unsure about anything, return an action of type "escalate" instead of
  guessing.
""".strip()


class LLMUnavailable(RuntimeError):
    """No API key / SDK — callers fall back to deterministic behavior."""


class TokenBudgetExceeded(RuntimeError):
    """DAILY_TOKEN_BUDGET spent; non-critical LLM work pauses until tomorrow."""


class SchemaValidationError(RuntimeError):
    pass


def _validate(payload: dict, schema: dict) -> None:
    if not isinstance(payload, dict):
        raise SchemaValidationError("model returned %s, expected object" % type(payload).__name__)
    missing = [k for k in schema.get("required", []) if k not in payload]
    if missing:
        raise SchemaValidationError("missing required keys: %s" % missing)


def complete(system: str, messages: List[dict], schema: Optional[dict] = None,
             model: Optional[str] = None, agent: str = "llm",
             max_tokens: int = 2000):
    """One Claude call. Returns text, or a validated dict when schema given."""
    key = config.anthropic_api_key()
    if not key:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
    spent = audit.tokens_spent_today()
    budget = config.daily_token_budget()
    if spent >= budget:
        raise TokenBudgetExceeded("daily token budget spent (%d/%d)" % (spent, budget))
    try:
        import anthropic
    except ImportError as exc:
        raise LLMUnavailable("anthropic SDK not installed (pip install anthropic)") from exc

    client = anthropic.Anthropic(api_key=key)
    model = model or config.agent_model()
    full_system = GLOBAL_GUARDRAILS + "\n\n" + system
    kwargs = {"model": model, "max_tokens": max_tokens,
              "system": full_system, "messages": messages}
    if schema is not None:
        kwargs["tools"] = [{"name": "emit", "description": "Return the structured result.",
                            "input_schema": schema}]
        kwargs["tool_choice"] = {"type": "tool", "name": "emit"}

    last_error = None
    for attempt in range(2):
        response = client.messages.create(**kwargs)
        tokens = int(getattr(response.usage, "input_tokens", 0)
                     + getattr(response.usage, "output_tokens", 0))
        audit.record(agent, "llm", "model call (attempt %d)" % (attempt + 1),
                     model=model, tokens=tokens)
        if schema is None:
            return "".join(b.text for b in response.content if b.type == "text")
        payload = next((b.input for b in response.content if b.type == "tool_use"), None)
        try:
            _validate(payload, schema)
            return payload
        except SchemaValidationError as exc:
            last_error = exc
            kwargs["messages"] = messages + [
                {"role": "assistant", "content": json.dumps(payload, default=str)},
                {"role": "user", "content": "Invalid: %s. Call `emit` again with a "
                                            "valid payload matching the schema." % exc},
            ]
    raise last_error
