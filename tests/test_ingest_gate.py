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


def test_blank_required_text_field_fails_the_gate(tmp_path):
    cfg = make_cfg(tmp_path)
    rows = GOOD_SETTLE
    # 20 rows, 4 with a blank required 'origin' (20% > 5% gate)
    for i in range(20):
        origin = "" if i < 4 else "Dallas"
        rows += f"L{i},U01,2026-03-01,{origin},Memphis,Cargill,1200,400,420,240,0,25\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    with pytest.raises(DataQualityError) as exc:
        load_feed(cfg, "settlements")
    assert "origin" in str(exc.value)


def test_blank_required_text_row_is_dropped_under_gate(tmp_path):
    cfg = make_cfg(tmp_path)
    rows = GOOD_SETTLE
    # 100 rows, 1 with blank customer (1% < gate) -> dropped, not grouped as ""
    for i in range(100):
        cust = "" if i == 0 else "Cargill"
        rows += f"L{i},U01,2026-03-01,Dallas,Memphis,{cust},1200,400,420,240,0,25\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    df = load_feed(cfg, "settlements")
    assert len(df) == 99
    assert "" not in set(df["customer"])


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


def test_header_only_feed_is_rejected_not_crashed(tmp_path):
    cfg = make_cfg(tmp_path)
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), GOOD_SETTLE)  # header, zero rows
    with pytest.raises(DataQualityError) as exc:
        load_feed(cfg, "settlements")
    assert "no usable rows" in str(exc.value)


def test_multiple_files_for_one_feed_are_concatenated(tmp_path):
    cfg = make_cfg(tmp_path)
    a = GOOD_SETTLE + "L1,U01,2026-03-01,Dallas,Memphis,Cargill,1200,400,420,240,0,25\n"
    b = GOOD_SETTLE + "L2,U02,2026-04-01,Dallas,Houston,Tyson,1100,350,380,210,0,31\n"
    _write(os.path.join(cfg.raw_dir, "settlements_2026-03.csv"), a)
    _write(os.path.join(cfg.raw_dir, "settlements_2026-04.csv"), b)
    df = load_feed(cfg, "settlements")
    assert len(df) == 2  # both monthly files loaded, not just the first
    assert set(df["load_id"]) == {"L1", "L2"}


def test_dayfirst_dates_parse_correctly_when_configured(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.data.setdefault("parsing", {})["dayfirst"] = True
    rows = GOOD_SETTLE
    # 05/04/2026 with dayfirst = 5 April; 20/04/2026 = 20 April (span 15 days)
    rows += "L1,U01,05/04/2026,Dallas,Memphis,Cargill,1200,400,420,240,0,25\n"
    rows += "L2,U01,20/04/2026,Dallas,Memphis,Cargill,1200,400,420,240,0,25\n"
    _write(os.path.join(cfg.raw_dir, "settlements.csv"), rows)
    df = load_feed(cfg, "settlements")
    span = (df["date"].max() - df["date"].min()).days
    assert span == 15, span  # not misread as month-first
