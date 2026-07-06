"""CEO Command Deck — cross-brand aggregation."""

import os

import yaml

from fleetvault.dashboard import collect_overview
from fleetvault.pipeline import run_analyze
from fleetvault.command import RecoveredValueLedger
from sample_data.generator import generate_sample_data
from .conftest import make_cfg


def _seed_client(clients_dir, name, stage):
    """Create a client dir at a given funnel stage under a temp clients_dir."""
    cdir = os.path.join(clients_dir, name)
    os.makedirs(cdir, exist_ok=True)
    data = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "clients", "sample", "config.yaml")))
    data["client"]["name"] = name
    with open(os.path.join(cdir, "config.yaml"), "w") as fh:
        yaml.safe_dump(data, fh)
    if stage == "prospect":
        return
    cfg = make_cfg(cdir)  # points raw/output under cdir
    generate_sample_data(cfg.raw_dir)
    res = run_analyze(cfg)  # writes findings/lane_pnl -> stage "audited"
    if stage == "command":
        RecoveredValueLedger(cdir).record_audit(res, "2026-07-06")


def test_overview_aggregates_funnel(tmp_path):
    clients_dir = str(tmp_path / "clients")
    os.makedirs(clients_dir)
    _seed_client(clients_dir, "Prospect Co", "prospect")
    _seed_client(clients_dir, "Audited Co", "audited")
    _seed_client(clients_dir, "Command Co", "command")

    o = collect_overview(clients_dir=clients_dir, runs_dir=None, repo_root=str(tmp_path))
    k = o["kpis"]
    assert k["clients_total"] == 3
    assert k["clients_on_command"] == 1
    assert k["clients_audited"] == 2          # audited + command
    assert k["clients_prospect"] == 1
    assert k["mrr"] == 10000.0                # 1 command client * $10k
    assert k["identified_for_clients_monthly"] > 20000   # two audited clients ~ $12.5k each
    assert {c["stage"] for c in o["clients"]} == {"prospect", "audited", "command"}


def test_overview_empty_is_safe(tmp_path):
    clients_dir = str(tmp_path / "empty")
    os.makedirs(clients_dir)
    o = collect_overview(clients_dir=clients_dir, runs_dir=None, repo_root=str(tmp_path))
    assert o["kpis"]["clients_total"] == 0
    assert o["kpis"]["mrr"] == 0
    assert o["kpis"]["recovery_pct"] == 0.0
    assert o["clients"] == []


def test_recovery_pct_and_recovered(tmp_path):
    clients_dir = str(tmp_path / "clients")
    os.makedirs(clients_dir)
    _seed_client(clients_dir, "Command Co", "command")
    # mark one category recovered
    RecoveredValueLedger(os.path.join(clients_dir, "Command Co")).mark_recovered("detention", "2026-07-06")
    o = collect_overview(clients_dir=clients_dir, runs_dir=None, repo_root=str(tmp_path))
    assert o["kpis"]["recovered_for_clients_monthly"] > 0
    assert 0 < o["kpis"]["recovery_pct"] <= 100


def test_pipeline_leads_counts_prospects_csv(tmp_path):
    clients_dir = str(tmp_path / "clients"); os.makedirs(clients_dir)
    with open(os.path.join(str(tmp_path), "prospects.csv"), "w") as fh:
        fh.write("dot,name\n1,A\n2,B\n3,C\n")
    o = collect_overview(clients_dir=clients_dir, runs_dir=None, repo_root=str(tmp_path))
    assert o["kpis"]["pipeline_leads"] == 3
