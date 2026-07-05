"""Data-quality gate and column-mapping behavior."""

import os

import pytest

from fleetvault.ingest import DataQualityError, load_feed
from .conftest import make_cfg


GOOD_SETTLE = (
    "load_id,unit,date,origin,dest,customer,rate,loaded_miles,total_miles,driver_pay,detention_billed,days_to_pay\n"
)


def _write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_gate_blocks_when_too_many_rows_unparseable(tmp_path):
    cfg = make_cfg(tmp_path)
    rows = GOOD_SETTLE
    # 20 rows, 3 with a non-numeric rate (15% > 5% gate)
    for i in range(20):
        rate = "NOT_A_NUMBER" if i < 3 else "1200"
        rows += f"L{i},U01,2026-03-01,Dallas,Memphis,Cargill,{rate},400,420,240,0,25\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    with pytest.raises(DataQualityError) as exc:
        load_feed(cfg, "settlements")
    assert "data-quality gate FAILED" in str(exc.value)
    assert "rate" in str(exc.value)


def test_gate_allows_small_residue(tmp_path):
    cfg = make_cfg(tmp_path)
    rows = GOOD_SETTLE
    # 100 rows, 2 bad (2% < 5% gate) -> passes, drops the 2
    for i in range(100):
        rate = "" if i < 2 else "1200"
        rows += f"L{i},U01,2026-03-01,Dallas,Memphis,Cargill,{rate},400,420,240,0,25\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    df = load_feed(cfg, "settlements")
    assert len(df) == 98
    assert df.attrs["quality_report"]["rows_dropped"] == 2


def test_missing_required_column_is_reported(tmp_path):
    cfg = make_cfg(tmp_path)
    # omit the 'rate' column entirely
    rows = "load_id,unit,date,origin,dest,customer,loaded_miles,total_miles,driver_pay\n"
    rows += "L1,U01,2026-03-01,Dallas,Memphis,Cargill,400,420,240\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    with pytest.raises(DataQualityError) as exc:
        load_feed(cfg, "settlements")
    assert "missing required columns" in str(exc.value)
    assert "rate" in str(exc.value)


def test_column_mapping_renames_client_specific_headers(tmp_path):
    """A client whose export uses different header names still loads via the map."""
    cfg = make_cfg(tmp_path)
    # remap settlements to a client that calls rate 'linehaul' and dest 'destination'
    cfg.data["column_maps"]["settlements"]["rate"] = "linehaul"
    cfg.data["column_maps"]["settlements"]["dest"] = "destination"
    rows = "load_id,unit,date,origin,destination,customer,linehaul,loaded_miles,total_miles,driver_pay\n"
    rows += "L1,U01,2026-03-01,Dallas,Memphis,Cargill,1200,400,420,240\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    df = load_feed(cfg, "settlements")
    assert "rate" in df.columns and "dest" in df.columns
    assert df.iloc[0]["rate"] == 1200
    assert df.iloc[0]["dest"] == "Memphis"


def test_missing_file_raises(tmp_path):
    cfg = make_cfg(tmp_path)
    with pytest.raises(DataQualityError):
        load_feed(cfg, "fuel")
