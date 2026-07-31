"""Marketing — the daily content engine behind the Marketer agent.

Owns the social posting calendar from marketing/social/launch-kit.md as code:
given a date, it knows exactly which post goes out on which channel, renders it
ready-to-paste (site URL substituted), and writes today's queue into the
operations directory — so the daily GitHub artifact always contains the post of
the day next to the outreach sequences.

The rotation mirrors the launch kit's two-week calendar (LinkedIn Mon/Wed,
X Tue/Thu, Fri alternates), then repeats. Weekends are engagement days: no new
post, just a reply-and-follow checklist. Voice rules ride along in every queue
file so the standards travel with the content.
"""

from __future__ import annotations

import os
from datetime import date as _date
from typing import Optional

DEFAULT_SITE = "https://fleetvault.example"

LINKEDIN_POSTS = [
    ("the flag plant",
     "We ran a 240-truck reference fleet through our audit engine — 90 days of "
     "settlements, fuel card, factoring, ELD. 16,098 loads.\n\nThe engine found "
     "$128,670/month walking out the door.\n\n"
     "Not fraud. Not waste anyone could see. Six quiet leaks:\n"
     "• $43,056 — lanes priced under market\n"
     "• $27,698 — empty miles nobody monetized\n"
     "• $24,134 — lanes below true breakeven after deadhead\n"
     "• $16,190 — detention earned at the dock, never invoiced\n"
     "• $13,584 — factoring fees drifted above market\n"
     "• $4,008 — fuel bought off-network + two hot-burning trucks\n\n"
     "None of it shows on a standard P&L. All of it is fixable.\n\n"
     "That's the published reference model — assumptions open, every figure "
     "traceable to its formula. Your fleet's real number takes ten minutes to "
     "get: the engine is free to run on your own data at {site}/audit."),
    ("the contrarian take",
     "Unpopular opinion: most fleets don't have a revenue problem. They have a "
     "leak problem.\n\nThe owner watches the loadboard. The CFO watches the P&L. "
     "Nobody watches the gap between the rate you billed and the rate the market "
     "pays — and that gap is usually the single biggest number we find.\n\n"
     "Under-market pricing on *profitable* lanes. You'd never look there. Your "
     "P&L says those lanes are fine. The market says you're short $0.08/mile on "
     "freight you already haul. At fleet scale that's six figures a year.\n\n"
     "Benchmark every lane. Keep every dollar. {site}"),
    ("the detention story",
     "Your driver sat at a dock for 4 hours last Tuesday. Your ELD knows. Your "
     "settlement doesn't.\n\nWe cross-referenced ELD dwell against settlements "
     "in our reference model: 119 loads over the free window with zero detention billed. "
     "~$3,100/month, earned and never invoiced — because no one connects dispatch "
     "data to billing data.\n\nThat's a process fix, not a negotiation. It pays "
     "for itself the first week."),
    ("the guarantee",
     "We just started guaranteeing our work: the FleetVault 5× Pledge.\n\n"
     "If your Margin Leak Audit doesn't identify at least 5× your Command "
     "subscription in recoverable margin, Command is free until it does.\n\n"
     "We can make that promise because the math is traceable — every dollar we "
     "claim, you can reconstruct by hand from your own data. Our 240-truck "
     "reference model returns 12.9×. {site}"),
    ("how it works",
     "How a Margin Leak Audit works, in 3 steps:\n"
     "1️⃣ You send 4 exports you already pull: settlements, fuel card, "
     "factoring, ELD dwell.\n"
     "2️⃣ We audit every mile: market-rate benchmarks per lane, true "
     "cost/mile after deadhead, detention join, fee audit, 13-week cash forecast.\n"
     "3️⃣ You get a ranked recovery plan — biggest leak first — plus the "
     "audit trail behind every number.\n"
     "Flat $1,500. Credited to month one. A week, not a quarter. {site}"),
]

X_POSTS = [
    ("the 240-truck number",
     "Our 240-truck reference model: 90 days of data, $128,670/mo found by the "
     "engine. Biggest leak? Lanes priced under market — freight already hauled, "
     "billed $0.08/mi short. Run your own data free: {site}/audit"),
    ("the ELD gap",
     "Your ELD knows your driver sat 4 hours. Your settlement doesn't. That gap "
     "is ~$16k/mo at enterprise scale."),
    ("deadhead math",
     "Deadhead isn't just a cost. Every empty mile is a truck driving past "
     "freight. Monetize the top corridors and it's worth ~$27k/mo on a 240-truck "
     "operation."),
    ("the pledge",
     "New: the FleetVault 5× Pledge. Audit doesn't find 5× the "
     "subscription? It's free until it does. Traceable math or it doesn't "
     "count. {site}"),
    ("the six leaks",
     "The six leaks every fleet has, ranked by size: under-market rates > "
     "deadhead > losing lanes > unbilled detention > factoring drift > fuel. "
     "Audit them in that order."),
]

# Two-week rotation, keyed by (week parity, weekday). Mirrors the launch kit.
_SCHEDULE = {
    (0, 0): ("LinkedIn", LINKEDIN_POSTS, 0),   # Mon W1: flag plant
    (0, 1): ("X", X_POSTS, 0),                 # Tue W1
    (0, 2): ("LinkedIn", LINKEDIN_POSTS, 2),   # Wed W1: detention story
    (0, 3): ("X", X_POSTS, 1),                 # Thu W1
    (0, 4): ("X", X_POSTS, 4),                 # Fri W1: the six leaks
    (1, 0): ("LinkedIn", LINKEDIN_POSTS, 1),   # Mon W2: contrarian
    (1, 1): ("X", X_POSTS, 2),                 # Tue W2
    (1, 2): ("LinkedIn", LINKEDIN_POSTS, 3),   # Wed W2: guarantee
    (1, 3): ("X", X_POSTS, 3),                 # Thu W2
    (1, 4): ("LinkedIn", LINKEDIN_POSTS, 4),   # Fri W2: how it works
}

RULES = (
    "- Numbers only from real runs (sample fleets are labeled as such on the site).\n"
    "- No engagement bait, no fake urgency. The audit trail is the brand.\n"
    "- Every post links to the live site once, at the end.\n"
    "- Reply to every comment within the day — owners buy from people who answer."
)


def plan_for(as_of: str, site_url: str = DEFAULT_SITE) -> dict:
    """The content plan for one date. Weekends are engagement days."""
    day = _date.fromisoformat(as_of)
    # Anchor parity to a fixed epoch Monday, not ISO week numbers — 53-week ISO
    # years (e.g. 2026) would otherwise repeat one week's slate twice in a row.
    epoch = _date(2026, 7, 6)   # a Monday; week-1 slate
    parity = ((day - epoch).days // 7) % 2
    slot = _SCHEDULE.get((parity, day.weekday()))
    if day.weekday() >= 5 or slot is None:
        return {"date": as_of, "channel": None, "slot": "engagement day",
                "body": None,
                "checklist": ["Reply to every comment on this week's posts",
                              "Follow/connect 10 fleet owners or freight CFOs",
                              "Note which post pulled best — feeds next week"]}
    channel, posts, idx = slot
    name, body = posts[idx]
    return {"date": as_of, "channel": channel, "slot": name,
            "body": body.replace("{site}", site_url), "checklist": []}


def write_social_queue(ops_dir: str, as_of: str, site_url: str = DEFAULT_SITE,
                       stats: Optional[dict] = None) -> dict:
    """Write today's ready-to-paste queue file. Returns plan + path."""
    os.makedirs(ops_dir, exist_ok=True)
    plan = plan_for(as_of, site_url)
    lines = [f"# Social queue — {as_of}", ""]
    if stats:
        lines.append(f"_Context (internal, not for posting): "
                     f"{stats.get('pipeline_leads', 0):,} leads in pipeline · "
                     f"MRR ${stats.get('mrr', 0):,.0f}_")
        lines.append("")
    if plan["channel"]:
        lines += [f"## Post today → **{plan['channel']}** ({plan['slot']})", "",
                  "```", plan["body"], "```", "",
                  "Paste as-is. One post, no edits needed."]
    else:
        lines += ["## No new post today — engagement day", ""]
        lines += [f"- [ ] {item}" for item in plan["checklist"]]
    lines += ["", "## Rules", RULES, ""]
    path = os.path.join(ops_dir, f"social-queue-{as_of}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    plan["path"] = path
    return plan
