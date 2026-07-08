"""Marketer agent — the daily social content queue."""

import os

from fleetvault.marketing import LINKEDIN_POSTS, X_POSTS, plan_for, write_social_queue


def test_weekday_rotation_matches_the_launch_calendar():
    # 2026-07-06 is a Monday in ISO week 28 (even parity -> W1 row).
    monday_w1 = plan_for("2026-07-06")
    assert monday_w1["channel"] == "LinkedIn" and monday_w1["slot"] == "the flag plant"
    monday_w2 = plan_for("2026-07-13")           # next Monday flips parity
    assert monday_w2["slot"] == "the contrarian take"
    friday_w1 = plan_for("2026-07-10")
    assert friday_w1["channel"] == "X" and friday_w1["slot"] == "the six leaks"


def test_weekend_is_an_engagement_day():
    plan = plan_for("2026-07-11")                # Saturday
    assert plan["channel"] is None
    assert plan["checklist"]


def test_site_url_is_substituted():
    plan = plan_for("2026-07-06", site_url="https://app.fleetvault.com")
    assert "https://app.fleetvault.com" in plan["body"]
    assert "{site}" not in plan["body"]


def test_every_post_follows_the_voice_rules():
    for _, body in LINKEDIN_POSTS + X_POSTS:
        assert body.count("{site}") <= 1          # at most one link, at the end
        assert "🔥" not in body and "URGENT" not in body.upper()


def test_write_social_queue_produces_paste_ready_file(tmp_path):
    plan = write_social_queue(str(tmp_path), "2026-07-06",
                              site_url="https://app.fleetvault.com",
                              stats={"pipeline_leads": 43492, "mrr": 10000})
    assert os.path.isfile(plan["path"])
    text = open(plan["path"], encoding="utf-8").read()
    assert "LinkedIn" in text and "$128,670" in text
    assert "43,492 leads" in text                 # internal context line
    assert "not for posting" in text              # ...and clearly labeled as such


def test_marketer_agent_in_the_crew(tmp_path):
    from fleetvault.agents import MarketerAgent, OpsContext
    ctx = OpsContext(client="sample", as_of="2026-07-08", ops_dir=str(tmp_path / "ops"))
    r = MarketerAgent().run(ctx)
    assert r.ok and r.metrics["channel"] in ("LinkedIn", "X", "none")
