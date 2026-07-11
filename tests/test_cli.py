"""CLI — every subcommand runs end-to-end against a tmp sample client (no network)."""

import runpy
import sys

import pytest

import fleetvault.cli as cli
from fleetvault.ingest import DataQualityError
from sample_data.generator import generate_sample_data
from tests.conftest import make_cfg


@pytest.fixture(scope="module")
def cli_cfg(tmp_path_factory):
    root = tmp_path_factory.mktemp("cli_client")
    cfg = make_cfg(root)
    generate_sample_data(cfg.raw_dir)
    return cfg


@pytest.fixture
def use_cfg(cli_cfg, monkeypatch):
    monkeypatch.setattr(cli, "load_client_config", lambda name: cli_cfg)
    return cli_cfg


def test_gen_sample(use_cfg, capsys):
    assert cli.main(["gen-sample"]) == 0
    assert "Generated sample data" in capsys.readouterr().out


def test_ingest(use_cfg, capsys):
    assert cli.main(["ingest"]) == 0
    out = capsys.readouterr().out
    assert "Data-quality gate passed" in out
    assert "settlements" in out


def test_analyze_writes_artifacts(use_cfg, capsys, tmp_path):
    assert cli.main(["analyze"]) == 0
    out = capsys.readouterr().out
    assert "Recoverable margin by category" in out
    assert "TOTAL" in out
    import os
    assert os.path.isfile(os.path.join(use_cfg.output_dir, "audit_trail.csv"))
    assert os.path.isfile(os.path.join(use_cfg.output_dir, "findings_summary.csv"))


def test_report_without_pdf(use_cfg, capsys):
    assert cli.main(["report", "--no-pdf"]) == 0
    out = capsys.readouterr().out
    assert "DOCX:" in out
    assert "PDF:" not in out or "skipped" in out


def test_run_end_to_end(use_cfg, capsys):
    assert cli.main(["run", "--no-pdf"]) == 0
    out = capsys.readouterr().out
    assert "ingest" in out and "analyze period" in out
    assert "DOCX:" in out and "Audit trail:" in out


def test_command_alerts(use_cfg, capsys):
    assert cli.main(["command", "alerts"]) == 0
    assert "Command · alerts" in capsys.readouterr().out


def test_command_monday(use_cfg, capsys):
    assert cli.main(["command", "monday"]) == 0
    out = capsys.readouterr().out
    assert "Net lane margin" in out and "Report:" in out


def test_command_ledger_record_and_recover(use_cfg, capsys):
    assert cli.main(["command", "ledger", "--record", "--recovered", "lanes"]) == 0
    out = capsys.readouterr().out
    assert "Recorded current findings" in out
    assert "Marked 'lanes' recovered." in out
    assert "Identified:" in out and "Recovered:" in out


def test_command_ledger_unknown_category(use_cfg, capsys):
    assert cli.main(["command", "ledger", "--recovered", "bogus"]) == 0
    assert "No ledger entry for 'bogus'" in capsys.readouterr().out


def test_agents_list(capsys):
    assert cli.main(["agents", "list"]) == 0
    out = capsys.readouterr().out
    assert "Prospector" in out and "worker agents" in out


def _fake_digest(ok):
    return {"ok": ok, "agents": [
        {"ok": True, "agent": "Prospector", "role": "leads", "summary": "12 prospects"},
        {"ok": ok, "agent": "Analyst", "role": "audit", "summary": "done" if ok else "boom"},
    ]}


def test_agents_run_ok(monkeypatch, capsys):
    import fleetvault.agents as agents
    monkeypatch.setattr(agents, "run_operations",
                        lambda client, only=None: _fake_digest(True))
    assert cli.main(["agents", "run", "--only", "Prospector,Analyst"]) == 0
    assert "Operations OK" in capsys.readouterr().out


def test_agents_run_failure_exit_code(monkeypatch, capsys):
    import fleetvault.agents as agents
    monkeypatch.setattr(agents, "run_operations",
                        lambda client, only=None: _fake_digest(False))
    assert cli.main(["agents", "run"]) == 1
    assert "had failures" in capsys.readouterr().out


def test_data_quality_gate_exit_code(use_cfg, monkeypatch, capsys):
    def boom(cfg):
        raise DataQualityError("settlements: 40% of rows failed to parse")
    monkeypatch.setattr(cli, "run_ingest", boom)
    assert cli.main(["ingest"]) == 2
    err = capsys.readouterr().err
    assert "DATA QUALITY GATE FAILED" in err
    assert "No report was produced" in err


def test_unknown_client_exit_code(capsys):
    assert cli.main(["ingest", "--client", "no-such-client"]) == 2
    assert "No config for client 'no-such-client'" in capsys.readouterr().err


def test_python_m_fleetvault_entrypoint(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["fleetvault", "agents", "list"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("fleetvault", run_name="__main__")
    assert exc.value.code == 0
    assert "Prospector" in capsys.readouterr().out
