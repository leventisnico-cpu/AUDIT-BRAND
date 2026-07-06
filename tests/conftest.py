"""Shared fixtures: build an audit off freshly-generated sample data in a tmp dir."""

import os

import pytest
import yaml

import fleetvault.config as C
from fleetvault.analysis import run_analysis
from fleetvault.config import ClientConfig
from fleetvault.ingest import ingest_all
from sample_data.generator import generate_sample_data


def _sample_config_data():
    with open(os.path.join(C.CLIENTS_DIR, "sample", "config.yaml"), "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def make_cfg(root) -> ClientConfig:
    raw = os.path.join(str(root), "raw")
    out = os.path.join(str(root), "output")
    os.makedirs(raw, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    data = _sample_config_data()
    return ClientConfig(name=data["client"]["name"], root=str(root), raw_dir=raw, output_dir=out, data=data)


@pytest.fixture(scope="session")
def sample_client(tmp_path_factory):
    root = tmp_path_factory.mktemp("sample_client")
    cfg = make_cfg(root)
    info = generate_sample_data(cfg.raw_dir)
    return cfg, info


@pytest.fixture(scope="session")
def audit(sample_client):
    cfg, _ = sample_client
    feeds = ingest_all(cfg)
    res = run_analysis(cfg, feeds)
    return cfg, feeds, res
