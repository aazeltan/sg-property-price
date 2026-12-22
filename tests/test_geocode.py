import sys
from pathlib import Path

import pandas as pd
import pytest
import requests

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice import geocode  # noqa: E402

HIT = {"SEARCHVAL": "X", "BLK_NO": "1", "ROAD_NAME": "AVENUE 1", "LATITUDE": "1.36", "LONGITUDE": "103.85", "POSTAL": "560406"}


class FakeOneMap:
    """Stands in for requests.get. Queries containing a word in `down` fail."""

    def __init__(self, results=None, down=(), expired=()):
        self.results, self.down, self.expired = results or {}, down, expired
        self.queries, self.headers = [], None

    def __call__(self, url, params, headers, timeout):
        query = params["searchVal"]
        self.queries.append(query)
        self.headers = headers
        if any(word in query for word in self.down):
            raise requests.ConnectionError("down")
        results = self.results.get(query, [])
        resp = requests.Response()
        resp.status_code = 401 if query in self.expired else 200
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
    results = {"1 AVE 1": [HIT], "2 AVE 1": [{**HIT, "BLK_NO": "2"}]}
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
    fake = onemap(results={"1 AVE 1": [HIT]}, down=["9"])
    with pytest.raises(geocode.OneMapError):
        geocode.geocode_addresses(addresses("1", *[f"9{i}" for i in range(60)]), cache)
    assert len(pd.read_csv(cache)) == 1
    assert len(set(fake.queries)) == geocode.BATCH_SIZE  # later batches never sent


@pytest.mark.parametrize("down", [["STATION"], ["LRT"], []])  # all fail, half fail, no matches
def test_mrt_failure_leaves_no_file(onemap, tmp_path, down):
    path = tmp_path / "mrt.csv"
    onemap(down=down)
    with pytest.raises(geocode.OneMapError):
        geocode.fetch_mrt_stations(path)
    assert not path.exists()


def test_mrt_stations_saved(onemap, tmp_path):
    path = tmp_path / "mrt.csv"
    onemap(results={"MRT STATION": [{**HIT, "SEARCHVAL": "BISHAN MRT STATION (NS17)"}, HIT]})
    assert geocode.fetch_mrt_stations(path)["station"].tolist() == ["BISHAN MRT STATION"]
    assert path.exists()


def test_token_is_sent(onemap, monkeypatch):
    monkeypatch.setenv("ONEMAP_TOKEN", "abc")
    fake = onemap()
    geocode.geocode_address("1", "AVE 1")
    assert fake.headers == {"Authorization": "Bearer abc"}


def test_expired_token_stops_at_once_and_keeps_progress(onemap, tmp_path):
    cache = tmp_path / "cache.csv"
    fake = onemap(results={"1 AVE 1": [HIT]}, expired=["2 AVE 1"])
    with pytest.raises(geocode.OneMapError, match="ONEMAP_TOKEN"):
        geocode.geocode_addresses(addresses("1", "2", "3"), cache)
    assert len(fake.queries) == 3  # each asked once, no retries
    # the rejected address is left out so the next run retries it
    assert pd.read_csv(cache, dtype={"block": str})["block"].tolist() == ["1", "3"]


@pytest.mark.parametrize("block, street, result, ok", [
    ("67", "C'WEALTH DR", ("67", "COMMONWEALTH DRIVE"), True),
    ("1", "ST. GEORGE'S RD", ("1", "SAINT GEORGE'S ROAD"), True),
    ("15", "HOLLAND DR", ("15", "HOLLAND GROVE DRIVE"), False),  # demolished; different road
    ("7", "SELETAR WEST FARMWAY 6", ("11", "SELETAR WEST FARMWAY 7"), False),
    ("308", "ANG MO KIO AVE 1", ("308C", "ANG MO KIO AVENUE 1"), True),  # rebuilt on the same site
    ("30", "ANG MO KIO AVE 1", ("308", "ANG MO KIO AVENUE 1"), False),
])
def test_only_accepts_the_right_address(block, street, result, ok):
    match = geocode._pick_match([{"BLK_NO": result[0], "ROAD_NAME": result[1]}], block, street)
    assert (match is not None) == ok


def test_opening_dates_joined_by_code():
    stations = pd.DataFrame({
        "station": ["BISHAN", "BISHAN", "CITY HALL", "JURONG EAST", "DEFU"],
        "codes": ["NS17", "CC15", "EW13 / NS25", "JE5", "CR07"],
        "lat": 1.3, "lon": 103.8,
    })
    out = geocode.add_opening_dates(stations)
    assert dict(zip(out["codes"], out["opened"].dt.strftime("%Y-%m-%d"))) == {
        "NS17": "1987-11-07", "CC15": "2009-05-28",  # each line has its own date
        "EW13 / NS25": "1987-12-12",
        "JE5": "1988-11-05",  # listed under a future code but open since 1988
    }  # Defu is not open, so it is dropped


def test_openings_file_is_valid():
    df = pd.read_csv(geocode.OPENINGS_PATH, parse_dates=["opened"])
    assert df["code"].is_unique
    assert df.notna().all().all()
    assert df["opened"].min() == pd.Timestamp("1987-11-07")  # first MRT section
