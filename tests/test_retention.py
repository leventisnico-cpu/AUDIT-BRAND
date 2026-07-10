"""Net retention tracker — (start − lost) / start, monthly, from real accounts."""

from datetime import datetime, timezone

from fleetvault.accounts import AccountStore
from fleetvault.dashboard import net_retention


def _ts(y, m, d):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp())


def _store(tmp_path):
    store = AccountStore(str(tmp_path / "accounts.db"))
    # 10 Command clients on the books before June...
    for i in range(10):
        store.upsert(f"fleet{i}@x.example", "command",
                     subscription_id=f"sub_{i}", now=_ts(2026, 5, 10))
    # ...one cancels mid-June
    store.set_status_by_subscription("sub_0", "canceled", now=_ts(2026, 6, 15))
    return store


def test_workbook_formula_and_bands(tmp_path):
    rows = net_retention(months=3, store=_store(tmp_path), now=_ts(2026, 7, 8))
    by_month = {r["month"]: r for r in rows}
    june = by_month["2026-06"]
    assert june["clients_start"] == 10 and june["clients_lost"] == 1
    assert june["net_retention_pct"] == 90.0 and june["band"] == "great"
    july = by_month["2026-07"]                      # canceled client no longer counted
    assert july["clients_start"] == 9 and july["clients_lost"] == 0
    assert july["net_retention_pct"] == 100.0
    may = by_month["2026-05"]                       # nobody predates May
    assert may["clients_start"] == 0 and may["net_retention_pct"] is None


def test_poor_band_below_80(tmp_path):
    store = AccountStore(str(tmp_path / "a.db"))
    for i in range(5):
        store.upsert(f"f{i}@x.example", "command", subscription_id=f"s{i}",
                     now=_ts(2026, 5, 1))
    for i in range(2):                               # lose 2 of 5 -> 60%
        store.set_status_by_subscription(f"s{i}", "canceled", now=_ts(2026, 6, 5))
    june = net_retention(months=1, store=store, now=_ts(2026, 6, 30))[0]
    assert june["net_retention_pct"] == 60.0 and june["band"] == "poor"


def test_overview_carries_latest_retention(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "accounts.db"))
    _store(tmp_path)
    from fleetvault import dashboard
    o = dashboard.collect_overview()
    assert "net_retention" in o
    assert o["kpis"]["net_retention_pct"] is not None
