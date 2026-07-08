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
