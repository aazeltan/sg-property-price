import sys
from pathlib import Path

import pandas as pd
import pytest
import requests

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice import geocode  # noqa: E402

HIT = {"SEARCHVAL": "X", "LATITUDE": "1.36", "LONGITUDE": "103.85", "POSTAL": "560406"}


class FakeOneMap:
    """Stands in for requests.get. Queries containing a word in `down` fail."""

    def __init__(self, results=None, down=()):
        self.results, self.down, self.queries = results or {}, down, []

    def __call__(self, url, params, timeout):
        query = params["searchVal"]
        self.queries.append(query)
        if any(word in query for word in self.down):
            raise requests.ConnectionError("down")
        results = self.results.get(query, [])
        resp = requests.Response()
        resp.status_code = 200
        resp.json = lambda: {"found": len(results), "totalNumPages": 1, "results": results}
        return resp


@pytest.fixture
def onemap(monkeypatch):
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)

    def install(**kwargs):
        fake = FakeOneMap(**kwargs)
        monkeypatch.setattr(geocode.requests, "get", fake)
        return fake

    return install


def addresses(*blocks):
    return pd.DataFrame({"block": blocks, "street_name": ["AVE 1"] * len(blocks)})


def test_failed_lookup_is_retried_next_run(onemap, tmp_path):
    cache = tmp_path / "cache.csv"
    results = {"1 AVE 1": [HIT], "2 AVE 1": [HIT]}
    onemap(results=results, down=["2 AVE"])
    assert geocode.geocode_addresses(addresses("1", "2"), cache)["block"].tolist() == ["1"]

    fake = onemap(results=results)
    out = geocode.geocode_addresses(addresses("1", "2"), cache)
    assert fake.queries == ["2 AVE 1"]  # only the failed one is looked up again
    assert len(out) == 2 and out["lat"].notna().all()


def test_unknown_address_is_cached(onemap, tmp_path):
    cache = tmp_path / "cache.csv"
    onemap()
    assert geocode.geocode_addresses(addresses("1"), cache)["lat"].isna().all()
    fake = onemap()
    geocode.geocode_addresses(addresses("1"), cache)
    assert fake.queries == []


def test_outage_stops_early_and_keeps_progress(onemap, tmp_path):
    cache = tmp_path / "cache.csv"
    onemap(results={"1 AVE 1": [HIT]}, down=["9"])
    with pytest.raises(geocode.OneMapError):
        geocode.geocode_addresses(addresses("1", *[f"9{i}" for i in range(20)]), cache)
    assert len(pd.read_csv(cache)) == 1


@pytest.mark.parametrize("down", [["STATION"], ["LRT"], []])  # all fail, half fail, no matches
def test_mrt_failure_leaves_no_file(onemap, tmp_path, down):
    path = tmp_path / "mrt.csv"
    onemap(down=down)
    with pytest.raises(geocode.OneMapError):
        geocode.fetch_mrt_stations(path)
    assert not path.exists()


def test_mrt_stations_saved(onemap, tmp_path):
    path = tmp_path / "mrt.csv"
    onemap(results={"MRT STATION": [{**HIT, "SEARCHVAL": "BISHAN MRT STATION"}, HIT]})
    assert geocode.fetch_mrt_stations(path)["station"].tolist() == ["BISHAN MRT STATION"]
    assert path.exists()
