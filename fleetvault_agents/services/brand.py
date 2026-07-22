"""Brand voice + compliance, sourced from the engine — never re-invented.

The per-truck leak rate, the 5x Pledge floor, and the CAN-SPAM signature all
come from fleetvault.outreach so every number an agent cites reconstructs
from the same audited math the engine ships (guardrail 5), and the pledge is
only cited when the prospect's own fleet size clears 5x (guardrail 4).
"""

from __future__ import annotations

from fleetvault.outreach import (                       # noqa: F401 — re-exports
    AUDIT_PRICE,
    COMMAND_PRICE,
    PER_TRUCK_MONTHLY,
    PLEDGE_FLOOR,
    render_signature,
    sender_profile,
)

BRAND_TAGLINE = "FleetVault — Know every mile. Keep every dollar."

VOICE = (
    "Plain-spoken, specific, calm. Numbers over adjectives. No hype, no "
    "exclamation marks, no fake urgency. Plain-text email. We sell "
    "arithmetic, not adrenaline."
)


def estimated_monthly_leak(power_units: int) -> float:
    """The one leak formula agents may cite: fleet size x audited $/truck/mo."""
    return max(0, int(power_units)) * PER_TRUCK_MONTHLY


def qualifies_for_pledge(power_units: int) -> bool:
    return estimated_monthly_leak(power_units) / COMMAND_PRICE >= PLEDGE_FLOOR


def compliance_footer() -> str:
    """CAN-SPAM block: identity, physical address, working opt-out."""
    return render_signature()
