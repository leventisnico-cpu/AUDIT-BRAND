"""Tool registry. Every tool declares its blast radius so the framework —
not per-agent code — can enforce the approval gate.

    @tool(side_effect="irreversible", scopes=["gmail.send"])
    def send_email(to, subject, body): ...

side_effect ∈ {none, reversible, irreversible}:
  none         pure reads / computations — always safe
  reversible   internal writes (our DB, drafts) — executed autonomously
  irreversible external consequences (send, publish, refund, delete) —
               ALWAYS routed through the approval queue
"""

from __future__ import annotations

from typing import Callable, Dict, Optional

SIDE_EFFECTS = ("none", "reversible", "irreversible")


class ToolSpec:
    def __init__(self, name: str, fn: Callable, side_effect: str, scopes):
        self.name = name
        self.fn = fn
        self.side_effect = side_effect
        self.scopes = tuple(scopes or ())

    def __repr__(self):
        return "ToolSpec(%s, side_effect=%s)" % (self.name, self.side_effect)


_REGISTRY: Dict[str, ToolSpec] = {}


def tool(side_effect: str = "none", scopes=(), name: Optional[str] = None):
    if side_effect not in SIDE_EFFECTS:
        raise ValueError("side_effect must be one of %s, got %r" % (SIDE_EFFECTS, side_effect))

    def decorator(fn: Callable) -> Callable:
        register(name or fn.__name__, fn, side_effect, scopes)
        return fn

    return decorator


def register(name: str, fn: Callable, side_effect: str, scopes=()) -> ToolSpec:
    if side_effect not in SIDE_EFFECTS:
        raise ValueError("side_effect must be one of %s, got %r" % (SIDE_EFFECTS, side_effect))
    spec = ToolSpec(name, fn, side_effect, scopes)
    _REGISTRY[name] = spec
    return spec


def get(name: str) -> ToolSpec:
    if name not in _REGISTRY:
        raise KeyError("unknown tool: %r (registered: %s)" % (name, sorted(_REGISTRY)))
    return _REGISTRY[name]


def exists(name: str) -> bool:
    return name in _REGISTRY


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def all_tools() -> Dict[str, ToolSpec]:
    return dict(_REGISTRY)


def run(name: str, **params):
    """Execute a registered tool. Callers upstream are responsible for the
    approval gate; this is the single choke point where execution happens."""
    return get(name).fn(**params)
