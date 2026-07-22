"""FleetVault Autonomous Operations OS — a fleet of always-on agents.

One shared framework (BaseAgent + approvals + audit + tools), many thin
agents. Every irreversible action (send, publish, refund) passes through the
approval queue; everything is written to the audit log; every agent is
DRY_RUN by default and carries a kill switch. See fleetvault_agents/README.md.
"""

__version__ = "0.1.0"
