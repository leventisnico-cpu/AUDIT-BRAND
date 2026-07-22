"""Env-driven configuration for the agents OS.

Everything is read at call time (never cached at import) so tests and
long-running workers pick up changes, and the whole system is inert by
default: agents are enabled but DRY_RUN until their flag is explicitly
flipped, and no external service is touched without its keys present.

Flag conventions (agent name "digital_twin" -> prefix "DIGITAL_TWIN"):
    AGENTS_ENABLED            global kill switch (default true)
    <AGENT>_ENABLED           per-agent kill switch (default true)
    <AGENT>_DRY_RUN           per-agent dry-run (default TRUE — live is opt-in)
"""

from __future__ import annotations

import datetime as _dt
import os

_TRUE = {"1", "true", "yes", "on", "t", "y"}
_FALSE = {"0", "false", "no", "off", "f", "n"}

DEFAULT_DAILY_CAP = 50
DEFAULT_WARMUP_SCHEDULE = "10,25,50"     # per-day cap for warm-up week 1, 2, 3+
DEFAULT_TOKEN_BUDGET = 500_000           # LLM tokens/day across the whole fleet
DEFAULT_MODEL = "claude-sonnet-5"        # drafting default; override via AGENT_MODEL


def env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    return default


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


def _prefix(agent_name: str) -> str:
    return agent_name.strip().upper().replace("-", "_").replace(" ", "_")


def agents_enabled() -> bool:
    """Global kill switch — checked at the top of every run()."""
    return env_bool("AGENTS_ENABLED", True)


def agent_enabled(agent_name: str) -> bool:
    return agents_enabled() and env_bool(_prefix(agent_name) + "_ENABLED", True)


def agent_dry_run(agent_name: str) -> bool:
    """DRY_RUN is the default. Going live is an explicit, per-agent opt-in."""
    return env_bool(_prefix(agent_name) + "_DRY_RUN", True)


def database_url() -> str:
    """Postgres in prod (DATABASE_URL), SQLite locally — the switch is one var."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url
    return "sqlite:///operations/agents.db"


def owner_email() -> str:
    return os.environ.get("OWNER_EMAIL", "leventisnico@gmail.com").strip()


def anthropic_api_key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip()


def agent_model(strong: bool = False) -> str:
    if strong:
        return os.environ.get("AGENT_MODEL_STRONG",
                              os.environ.get("AGENT_MODEL", DEFAULT_MODEL)).strip()
    return os.environ.get("AGENT_MODEL", DEFAULT_MODEL).strip()


def daily_token_budget() -> int:
    return env_int("DAILY_TOKEN_BUDGET", DEFAULT_TOKEN_BUDGET)


def daily_cap() -> int:
    return env_int("DAILY_CAP", DEFAULT_DAILY_CAP)


def warmup_schedule() -> list:
    raw = os.environ.get("WARMUP_SCHEDULE", DEFAULT_WARMUP_SCHEDULE)
    caps = []
    for part in raw.split(","):
        try:
            caps.append(max(0, int(part.strip())))
        except ValueError:
            continue
    return caps or [int(x) for x in DEFAULT_WARMUP_SCHEDULE.split(",")]


def warmup_cap_today(today: "_dt.date" = None) -> int:
    """Effective outbound cap: min(DAILY_CAP, warm-up stage for this week).

    WARMUP_START (ISO date of the first live send day) advances the stage one
    step per week; unset means the ramp hasn't started, so the first (lowest)
    stage applies. This can only ever lower DAILY_CAP, never raise it.
    """
    schedule = warmup_schedule()
    start_raw = os.environ.get("WARMUP_START", "").strip()
    stage = 0
    if start_raw:
        try:
            start = _dt.date.fromisoformat(start_raw)
            today = today or _dt.date.today()
            stage = max(0, (today - start).days // 7)
        except ValueError:
            stage = 0
    stage = min(stage, len(schedule) - 1)
    return min(daily_cap(), schedule[stage])


# --- Service credentials (all optional; services fail closed without them) ---

def gmail_sender() -> str:
    return os.environ.get("GMAIL_SENDER", "").strip()


def google_sa_json_b64() -> str:
    return os.environ.get("GOOGLE_SA_JSON", "").strip()


def stripe_secret_key() -> str:
    return os.environ.get("STRIPE_SECRET_KEY", "").strip()


def socrata_token() -> str:
    return os.environ.get("SOCRATA_TOKEN", "").strip()
