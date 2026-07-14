"""Postmaster agent — sending-domain DNS health checks (mocked DoH, no network)."""

import io
import json
import urllib.parse
import urllib.request

from fleetvault import postmaster
from fleetvault.agents import OpsContext, PostmasterAgent


def _fake_doh(answers_by_name):
    """urlopen stub: answers_by_name maps (name, type) -> list of record strings,
    'FAIL' -> raise (lookup failure)."""
    def fake(request, timeout=None):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.full_url).query))
        val = answers_by_name.get((q["name"], q["type"]), [])
        if val == "FAIL":
            raise OSError("no egress")
        body = json.dumps({"Answer": [{"data": f'"{r}"'} for r in val]}).encode()

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R(body)
    return fake


def test_all_records_present(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_doh({
        ("fleetvault.com", "TXT"): ["v=spf1 include:_spf.google.com ~all"],
        ("google._domainkey.fleetvault.com", "TXT"): ["v=DKIM1; k=rsa; p=MIIB..."],
        ("_dmarc.fleetvault.com", "TXT"): ["v=DMARC1; p=quarantine"],
        ("fleetvault.com", "MX"): ["1 smtp.google.com."],
    }))
    r = postmaster.check_domain("Fleetvault.com")          # case-insensitive
    assert r["all_ok"] and r["missing"] == []
    assert "SPF ✓" in postmaster.summarize(r)


def test_missing_dkim_is_flagged_loudly(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_doh({
        ("fleetvault.com", "TXT"): ["v=spf1 include:_spf.google.com ~all"],
        ("_dmarc.fleetvault.com", "TXT"): ["v=DMARC1; p=none"],
        ("fleetvault.com", "MX"): ["1 smtp.google.com."],
        # DKIM name resolves to nothing
    }))
    r = postmaster.check_domain("fleetvault.com")
    assert r["checks"]["dkim"] == "missing" and not r["all_ok"]
    assert "FIX: DKIM" in postmaster.summarize(r)


def test_lookup_failure_is_unknown_not_missing(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_doh({
        ("fleetvault.com", "TXT"): "FAIL",
        ("google._domainkey.fleetvault.com", "TXT"): "FAIL",
        ("_dmarc.fleetvault.com", "TXT"): "FAIL",
        ("fleetvault.com", "MX"): "FAIL",
    }))
    r = postmaster.check_domain("fleetvault.com")
    assert all(v == "unknown" for v in r["checks"].values())
    assert r["missing"] == []                               # no false alarms offline


def test_agent_is_inert_without_the_domain_env(tmp_path, monkeypatch):
    monkeypatch.delenv("FLEETVAULT_SENDING_DOMAIN", raising=False)
    # Isolated repo_root: the REAL repo now commits sending-domain.txt, so the
    # inert path only exists when neither env nor file is present.
    ctx = OpsContext(client="sample", as_of="2026-07-13",
                     repo_root=str(tmp_path), ops_dir=str(tmp_path / "ops"))
    r = PostmasterAgent().run(ctx)
    assert r.ok and r.metrics == {"configured": False}
    assert "deliverability" not in ctx.cache


def test_agent_reports_and_caches_when_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_SENDING_DOMAIN", "fleetvault.com")
    monkeypatch.setattr(urllib.request, "urlopen", _fake_doh({
        ("fleetvault.com", "TXT"): ["v=spf1 ~all"],
        ("google._domainkey.fleetvault.com", "TXT"): ["v=DKIM1; p=X"],
        ("_dmarc.fleetvault.com", "TXT"): ["v=DMARC1; p=none"],
        ("fleetvault.com", "MX"): ["1 smtp.google.com."],
    }))
    ctx = OpsContext(client="sample", as_of="2026-07-13", ops_dir=str(tmp_path / "ops"))
    r = PostmasterAgent().run(ctx)
    assert r.ok and r.metrics["all_ok"] is True
    assert ctx.cache["deliverability"]["domain"] == "fleetvault.com"


def test_briefing_carries_the_deliverability_section(tmp_path):
    from fleetvault.assistant import build_briefing
    deliv = {"domain": "fleetvault.com",
             "checks": {"spf": "ok", "dkim": "missing", "dmarc": "ok", "mx": "ok"},
             "missing": ["dkim"], "all_ok": False}
    md = build_briefing("2026-07-13", [], {"active": 0}, deliverability=deliv)
    assert "## Deliverability" in md
    assert "DKIM ❌" in md and "Fix today" in md


def test_domain_from_committed_file_env_wins(tmp_path, monkeypatch):
    (tmp_path / "sending-domain.txt").write_text(
        "# the cold-outreach sending domain\nfleetvault.com\n", encoding="utf-8")
    monkeypatch.delenv("FLEETVAULT_SENDING_DOMAIN", raising=False)
    assert postmaster.sending_domain(str(tmp_path)) == "fleetvault.com"
    monkeypatch.setenv("FLEETVAULT_SENDING_DOMAIN", "other.com")
    assert postmaster.sending_domain(str(tmp_path)) == "other.com"   # env wins


def test_domain_file_absent_or_all_comments_is_inert(tmp_path, monkeypatch):
    monkeypatch.delenv("FLEETVAULT_SENDING_DOMAIN", raising=False)
    assert postmaster.sending_domain(str(tmp_path)) is None
    (tmp_path / "sending-domain.txt").write_text("# nothing yet\n", encoding="utf-8")
    assert postmaster.sending_domain(str(tmp_path)) is None
