"""fleetvault doctor — every subsystem connection check, both healthy and broken."""

import os

import pytest

import fleetvault.cli as cli
import fleetvault.doctor as doctor
from fleetvault.doctor import Check, healthy, run_checks
from sample_data.generator import generate_sample_data
from tests.conftest import make_cfg


@pytest.fixture(scope="module")
def doctor_cfg(tmp_path_factory):
    root = tmp_path_factory.mktemp("doctor_client")
    cfg = make_cfg(root)
    generate_sample_data(cfg.raw_dir)
    return cfg


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for var in ("STRIPE_SECRET_KEY", "STRIPE_PRICE_AUDIT", "STRIPE_PRICE_COMMAND",
                "FLEETVAULT_ADMIN_USER", "FLEETVAULT_ADMIN_PASSWORD",
                "FLEETVAULT_SESSION_SECRET", "STRIPE_WEBHOOK_SECRET",
                "FLEETVAULT_ASSISTANT_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "doctor.db"))


def test_full_run_is_healthy(doctor_cfg):
    checks = run_checks(cfg=doctor_cfg)
    by_name = {c.name: c for c in checks}
    assert healthy(checks)
    assert by_name["engine"].status == "ok"
    assert "recoverable" in by_name["engine"].detail
    assert by_name["audit-trail"].status == "ok"          # traceability guardrail
    assert by_name["report"].status == "ok"
    assert by_name["command"].status == "ok"
    assert by_name["prospector"].status == "ok"
    assert by_name["agents"].status == "ok"
    assert by_name["accounts"].status == "ok"
    # unconfigured surfaces are warnings, never failures — inert by design
    assert by_name["portal-env"].status == "warn"
    assert by_name["billing"].status == "warn"


def test_broken_engine_is_a_failure(tmp_path):
    # A client with no raw data and no sample_data auto-generation must fail
    # the engine check without crashing the doctor.
    cfg = make_cfg(tmp_path / "broken")
    cfg.data["client"]["name"] = "Broken Co."
    cfg.name = "Broken Co."
    checks = doctor._check_engine(cfg)
    assert checks[0].name == "engine" and checks[0].status == "fail"
    assert not healthy(checks)


def test_billing_modes(monkeypatch):
    assert doctor._check_billing().status == "warn"       # nothing configured
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    assert "missing STRIPE_PRICE" in doctor._check_billing().detail
    monkeypatch.setenv("STRIPE_PRICE_AUDIT", "price_a")
    monkeypatch.setenv("STRIPE_PRICE_COMMAND", "price_c")
    ok = doctor._check_billing()
    assert ok.status == "ok" and "TEST mode" in ok.detail
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_x")
    live = doctor._check_billing()
    assert live.status == "warn" and "LIVE MODE" in live.detail


def test_portal_env_unlocks_when_all_set(monkeypatch):
    assert doctor._check_portal()[-1].status == "warn"
    for var in ("FLEETVAULT_ADMIN_USER", "FLEETVAULT_ADMIN_PASSWORD",
                "FLEETVAULT_SESSION_SECRET", "STRIPE_WEBHOOK_SECRET",
                "FLEETVAULT_ASSISTANT_TOKEN"):
        monkeypatch.setenv(var, "x")
    env_check = doctor._check_portal()[-1]
    assert env_check.status == "ok"


def test_missing_files_are_warn_or_fail(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, "REPO_ROOT", str(tmp_path))
    assert doctor._check_outreach().status == "warn"      # no prospects yet
    assert doctor._check_prospector().status == "fail"    # census gone = broken
    assert doctor._check_meetings().status == "warn"      # feed empty, not broken


def test_meetings_schema_break_is_a_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, "REPO_ROOT", str(tmp_path))
    (tmp_path / "meetings.csv").write_text("when,who\n", encoding="utf-8")
    check = doctor._check_meetings()
    assert check.status == "fail" and "missing columns" in check.detail


def test_ops_digest_states(monkeypatch):
    import fleetvault.agents as agents
    monkeypatch.setattr(agents, "load_latest_operations", lambda: None)
    assert [c for c in doctor._check_agents() if c.name == "ops-digest"][0].status == "warn"
    monkeypatch.setattr(agents, "load_latest_operations",
                        lambda: {"as_of": "2026-07-11", "ok": True})
    digest = [c for c in doctor._check_agents() if c.name == "ops-digest"][0]
    assert digest.status == "ok" and "all green" in digest.detail


def test_cli_doctor_healthy(doctor_cfg, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_client_config", lambda name: doctor_cfg)
    assert cli.main(["doctor"]) == 0
    assert "Everything connects" in capsys.readouterr().out


def test_cli_doctor_broken(doctor_cfg, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_client_config", lambda name: doctor_cfg)
    monkeypatch.setattr(doctor, "run_checks",
                        lambda client="sample", cfg=None: [Check("engine", "fail", "boom")])
    assert cli.main(["doctor"]) == 1
    assert "BROKEN" in capsys.readouterr().out
