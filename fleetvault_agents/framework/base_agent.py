"""BaseAgent: perceive -> decide -> act, wrapped in kill switches, dry-run,
the approval gate, audit logging, and error capture.

Agents are thin subclasses: a name, a cadence, a perceive() that pulls data,
and a decide() that returns structured Actions referencing registered tools.
act() is generic — routing by the tool's declared side_effect is what makes
the trust model uniform across the whole fleet.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .. import config
from . import approvals, audit, notifier, tools


class Action:
    """A structured, validated intent. Never free-text -> action."""

    def __init__(self, tool: str, params: Optional[dict] = None,
                 rationale: str = "", dedupe_key: str = ""):
        if not tools.exists(tool):
            raise KeyError("Action references unregistered tool %r" % tool)
        self.tool = tool
        self.params = dict(params or {})
        self.rationale = rationale
        self.dedupe_key = dedupe_key

    def as_dict(self) -> dict:
        return {"tool": self.tool, "params": self.params,
                "rationale": self.rationale, "dedupe_key": self.dedupe_key}


class RunReport:
    def __init__(self, agent: str):
        self.agent = agent
        self.status = "ok"                # ok | disabled | error
        self.error = ""
        self.executed: List[dict] = []    # ran now (none/reversible, live)
        self.enqueued: List[int] = []     # approval ids (irreversible)
        self.skipped: List[dict] = []     # dry-run or dedupe skips

    def summary(self) -> str:
        return ("executed=%d enqueued=%d skipped=%d status=%s"
                % (len(self.executed), len(self.enqueued), len(self.skipped), self.status))


class BaseAgent:
    name = "base"
    cadence = "daily"

    # --- to be overridden by each agent --------------------------------------
    def perceive(self) -> Dict:
        return {}

    def decide(self, ctx: Dict) -> List[Action]:
        return []

    # --- generic machinery ----------------------------------------------------
    @property
    def enabled(self) -> bool:
        return config.agent_enabled(self.name)

    @property
    def dry_run(self) -> bool:
        return config.agent_dry_run(self.name)

    def act(self, actions: List[Action], report: RunReport) -> None:
        for action in actions:
            spec = tools.get(action.tool)
            if spec.side_effect == "irreversible":
                approval_id = approvals.enqueue(
                    self.name, action.tool, action.params,
                    action.rationale, dedupe_key=action.dedupe_key)
                if approval_id is None:
                    report.skipped.append({"tool": action.tool,
                                           "reason": "duplicate (dedupe_key)"})
                else:
                    report.enqueued.append(approval_id)
                continue
            if self.dry_run:
                report.skipped.append({"tool": action.tool, "reason": "dry-run",
                                       "params": action.params})
                audit.record(self.name, "act",
                             "dry-run: would execute %s — %s"
                             % (action.tool, action.rationale[:200]),
                             actions=[action.as_dict()])
                continue
            result = tools.run(action.tool, **action.params)
            report.executed.append({"tool": action.tool, "result": result})
            audit.record(self.name, "act", "executed %s — %s"
                         % (action.tool, action.rationale[:200]),
                         actions=[action.as_dict()])

    def run(self) -> RunReport:
        report = RunReport(self.name)
        if not self.enabled:
            report.status = "disabled"
            audit.record(self.name, "run", "skipped: kill switch off", status="skipped")
            return report
        try:
            ctx = self.perceive()
            audit.record(self.name, "perceive",
                         "context keys: %s" % sorted((ctx or {}).keys()))
            actions = self.decide(ctx or {})
            audit.record(self.name, "decide", "%d action(s)" % len(actions),
                         actions=[a.as_dict() for a in actions])
            self.act(actions, report)
            audit.record(self.name, "run", report.summary())
        except Exception as exc:                               # noqa: BLE001
            report.status = "error"
            report.error = str(exc)
            audit.record(self.name, "run", "run failed: %s" % exc,
                         status="error", error=str(exc))
            notifier.notify("Agent %s run FAILED: %s" % (self.name, exc),
                            level="error", agent=self.name)
        return report
