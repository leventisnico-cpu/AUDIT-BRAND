"""FMCSA prospector — adaptive SODA query building (no network)."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

import fmcsa_prospector as fp


def _url_params(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def _fake_urlopen(handler):
    """urlopen replacement: handler(url) -> python object, or raises."""
    def fake(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else request
        result = handler(url)               # may raise HTTPError/OSError
        body = json.dumps(result).encode()

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R(body)
    return fake


def _http_400(url, message="type mismatch"):
    return urllib.error.HTTPError(url, 400, message, {}, io.BytesIO(
        json.dumps({"message": message}).encode()))


METADATA_TEXT_PU = {"columns": [
    {"fieldName": "dot_number", "dataTypeName": "text"},
    {"fieldName": "nbr_power_unit", "dataTypeName": "text"},
    {"fieldName": "phy_state", "dataTypeName": "text"},
    {"fieldName": "phy_country", "dataTypeName": "text"},
]}


def test_variants_cast_text_power_units_to_number():
    columns = {"dot_number": "text", "nbr_power_unit": "text",
               "phy_state": "text", "phy_country": "text"}
    where, order = fp.build_query_variants(20, 150, None, columns)[0]
    assert "nbr_power_unit::number >= 20" in where
    assert "nbr_power_unit::number <= 150" in where
    assert order == "dot_number"


def test_variants_skip_cast_for_numeric_column_and_missing_extras():
    columns = {"nbr_power_unit": "number"}   # no dot/country/state columns
    where, order = fp.build_query_variants(30, 100, "TX", columns)[0]
    assert where == "nbr_power_unit >= 30 AND nbr_power_unit <= 100"
    assert order == ":id"                     # stable paging without dot column


def test_variants_include_metadata_free_fallbacks():
    variants = fp.build_query_variants(20, 150, None, {})
    wheres = [w for w, _ in variants]
    assert any("nbr_power_unit >= 20" in w and "phy_country" in w for w in wheres)
    assert any("nbr_power_unit::number >= 20" in w for w in wheres)


def test_download_census_falls_back_on_400(monkeypatch):
    calls = []

    def handler(url):
        calls.append(url)
        if "api/views" in url:
            return METADATA_TEXT_PU
        params = _url_params(url)
        if "::number" not in params["$where"] or "phy_country" in params["$where"]:
            # Pretend the API rejects everything except the bare cast query
            raise _http_400(url)
        return [{"dot_number": "1", "nbr_power_unit": "40"}]

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(handler))
    rows = fp.download_census(20, 150, None)
    assert rows == [{"dot_number": "1", "nbr_power_unit": "40"}]
    assert len(calls) >= 3                    # metadata + rejected + accepted


def test_download_census_surfaces_socrata_error_body(monkeypatch):
    def handler(url):
        if "api/views" in url:
            return METADATA_TEXT_PU
        raise _http_400(url, "no such column")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(handler))
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        fp.download_census(20, 150, None)
    assert "no such column" in str(excinfo.value.reason)


def test_download_census_works_when_metadata_fetch_fails(monkeypatch):
    def handler(url):
        if "api/views" in url:
            raise OSError("metadata endpoint down")
        return [{"dot_number": "2", "nbr_power_unit": "55"}]

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(handler))
    rows = fp.download_census(20, 150, None)
    assert rows[0]["dot_number"] == "2"


# --- business filters, outputs, CLI (the parts that feed real outreach) --------

def _row(**overrides):
    base = {"dot_number": "100", "legal_name": "ACME TRUCKING LLC", "dba_name": "",
            "nbr_power_unit": "50", "driver_total": "55",
            "phy_street": "1 Main St", "phy_city": "Austin", "phy_state": "TX",
            "phy_zip": "78701", "phy_country": "US", "status_code": "A",
            "auth_for_hire": "Y", "exempt_for_hire": "N",
            "company_officer_1": "JANE ROE", "telephone": "512-555-0100",
            "email_address": "ops@acmetrucking.com"}
    base.update(overrides)
    return base


def test_filter_carriers_applies_every_business_rule():
    rows = [
        _row(dot_number="1"),                                       # qualifies
        _row(dot_number="2", nbr_power_unit="10"),                  # too small
        _row(dot_number="3", nbr_power_unit="500"),                 # too big
        _row(dot_number="4", nbr_power_unit="junk"),                # unparseable
        _row(dot_number="5", phy_state="HI"),                       # not continental
        _row(dot_number="6", phy_country="CA"),                     # not US
        _row(dot_number="7", status_code="I"),                      # inactive
        _row(dot_number="8", auth_for_hire="N", exempt_for_hire="N"),  # private fleet
        _row(dot_number=""),                                        # no DOT number
    ]
    kept = fp.filter_carriers(rows, 20, 150, None)
    assert [fp.pick(r, "dot") for r in kept] == ["1"]


def test_filter_carriers_dedupes_by_dot_keeping_largest():
    rows = [_row(dot_number="9", nbr_power_unit="40"),
            _row(dot_number="9", nbr_power_unit="90"),
            _row(dot_number="9", nbr_power_unit="60")]
    kept = fp.filter_carriers(rows, 20, 150, None)
    assert len(kept) == 1
    assert kept[0]["_power_units"] == 90


def test_filter_carriers_sorts_by_power_units_desc():
    rows = [_row(dot_number="1", nbr_power_unit="30"),
            _row(dot_number="2", nbr_power_unit="120"),
            _row(dot_number="3", nbr_power_unit="70")]
    kept = fp.filter_carriers(rows, 20, 150, None)
    assert [r["_power_units"] for r in kept] == [120, 70, 30]


def test_filter_carriers_state_filter():
    rows = [_row(dot_number="1", phy_state="TX"), _row(dot_number="2", phy_state="OH")]
    kept = fp.filter_carriers(rows, 20, 150, "OH")
    assert [fp.pick(r, "dot") for r in kept] == ["2"]


def test_filter_carriers_without_status_or_authority_columns(capsys):
    # The monthly census file ships without these columns: rows must pass
    # through with a NOTE, not be silently dropped.
    rows = [{"dot_number": "1", "nbr_power_unit": "50", "phy_state": "TX",
             "phy_country": "US", "legal_name": "ACME"}]
    kept = fp.filter_carriers(rows, 20, 150, None)
    assert len(kept) == 1
    err = capsys.readouterr().err
    assert "no carrier-status column" in err
    assert "no for-hire authority columns" in err


def test_guess_website():
    assert fp.guess_website(_row()) == "acmetrucking.com"
    assert fp.guess_website(_row(email_address="owner@GMAIL.com")) == ""   # free mail
    assert fp.guess_website(_row(email_address="not-an-email")) == ""
    assert fp.guess_website(_row(email_address="x@acme.com.")) == "acme.com"
    assert fp.guess_website(_row(email_address="x@localhost")) == ""       # no TLD


def test_load_local_file_sniffs_delimiters(tmp_path):
    comma = tmp_path / "comma.csv"
    comma.write_text("DOT_NUMBER,LEGAL_NAME\n1,Acme\n", encoding="utf-8")
    pipe = tmp_path / "pipe.csv"
    pipe.write_text("DOT_NUMBER|LEGAL_NAME\n2|Bravo\n", encoding="utf-8")
    assert fp.load_local_file(str(comma)) == [{"dot_number": "1", "legal_name": "Acme"}]
    assert fp.load_local_file(str(pipe)) == [{"dot_number": "2", "legal_name": "Bravo"}]


def test_write_outputs_schemas(tmp_path):
    import csv
    carriers = fp.filter_carriers(
        [_row(dot_number="1"),
         _row(dot_number="2", company_officer_1="", email_address="")], 20, 150, None)
    prospects, finder = tmp_path / "prospects.csv", tmp_path / "finder.csv"
    fp.write_outputs(carriers, str(prospects), str(finder))

    with open(prospects, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["legal_name"] == "ACME TRUCKING LLC"
    assert rows[0]["dot_number"] == "1"
    assert rows[0]["power_units"] == "50"

    with open(finder, newline="", encoding="utf-8") as fh:
        finder_rows = list(csv.DictReader(fh))
    # carriers without an officer name are useless to an email finder
    assert len(finder_rows) == 1
    assert finder_rows[0] == {"full_name": "Jane Roe",
                              "company_name": "Acme Trucking Llc",
                              "website": "acmetrucking.com"}


def test_print_summary(capsys):
    carriers = fp.filter_carriers([_row(dot_number="1"), _row(dot_number="2", phy_state="OH")],
                                  20, 150, None)
    fp.print_summary(carriers)
    out = capsys.readouterr().out
    assert "Total carriers found: 2" in out
    assert "Top 10 states:" in out
    fp.print_summary([])   # empty pipeline must not crash
    assert "Total carriers found: 0" in capsys.readouterr().out


def _run_main(monkeypatch, *argv):
    monkeypatch.setattr(fp.sys, "argv", ["fmcsa_prospector.py"] + list(argv))
    fp.main()


def test_main_from_local_file(tmp_path, monkeypatch, capsys):
    census = tmp_path / "census.csv"
    census.write_text(
        "DOT_NUMBER,LEGAL_NAME,NBR_POWER_UNIT,PHY_STATE,PHY_COUNTRY,"
        "COMPANY_OFFICER_1,EMAIL_ADDRESS\n"
        "1,Acme,50,TX,US,Jane Roe,ops@acme.com\n"
        "2,TooSmall,5,TX,US,Bob,b@x.com\n", encoding="utf-8")
    out, finder = tmp_path / "p.csv", tmp_path / "f.csv"
    _run_main(monkeypatch, "--file", str(census),
              "--output", str(out), "--email-finder-output", str(finder))
    assert "Wrote 1 prospects" in capsys.readouterr().out
    assert out.is_file() and finder.is_file()


def test_main_downloads_when_no_file_given(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fp, "download_census",
                        lambda min_t, max_t, state: [
                            {"DOT_NUMBER": "1", "LEGAL_NAME": "Acme",
                             "NBR_POWER_UNIT": "50", "PHY_STATE": "TX",
                             "PHY_COUNTRY": "US"}])
    _run_main(monkeypatch, "--state", "TX",
              "--output", str(tmp_path / "p.csv"),
              "--email-finder-output", str(tmp_path / "f.csv"))
    assert "Wrote 1 prospects" in capsys.readouterr().out


def test_main_download_failure_prints_manual_instructions(monkeypatch, capsys):
    def boom(min_t, max_t, state):
        raise urllib.error.URLError("network blocked")
    monkeypatch.setattr(fp, "download_census", boom)
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch)
    assert exc.value.code == 1
    assert "COULD NOT DOWNLOAD" in capsys.readouterr().err


def test_main_rejects_non_continental_state(monkeypatch):
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, "--state", "HI")
    assert exc.value.code == 2


def test_main_rejects_inverted_truck_range(monkeypatch):
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, "--min-trucks", "100", "--max-trucks", "50")
    assert exc.value.code == 2
