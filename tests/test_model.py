import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.evaluate import report, walk_forward  # noqa: E402
from sgprice.flats import FlatFinder, UnknownFlat  # noqa: E402
from sgprice.model import FEATURES, PriceModel, market_now  # noqa: E402

SMALL = dict(n_estimators=80, num_leaves=15, n_jobs=2)


@pytest.fixture(scope="module")
def sales():
    """Three years of made-up sales where the true pricing rule is known."""
    rng = np.random.default_rng(0)
    n = 9000
    t = rng.integers(0, 36, n)
    block = rng.integers(0, 30, n)
    month = pd.Timestamp("2022-01-01") + pd.to_timedelta(0, "D")
    df = pd.DataFrame({
        "month": [month + pd.DateOffset(months=int(k)) for k in t],
        "block": block.astype(str), "street_name": "BEDOK NTH AVE 1",
        "town": np.where(block < 15, "BEDOK", "BISHAN"), "flat_type": np.where(block % 2, "4 ROOM", "5 ROOM"),
        "flat_model": "Model A", "floor_area_sqm": np.where(block % 2, 90.0, 115.0) + rng.integers(-3, 4, n),
        "storey_mid": rng.choice([2.0, 5.0, 8.0, 11.0], n), "lease_commence_date": 1980 + block,
        "lat": 1.30 + block / 1000, "lon": 103.8, "dist_cbd_km": 5.0, "dist_mrt_km": 0.5, "nearest_mrt": "X", "max_floor": 12.0,
    })
    df["year"] = df["month"].dt.year
    df["t_months"] = (df["year"] - 1990) * 12 + df["month"].dt.month - 1
    df["remaining_lease_yrs"] = 99.0 - (df["year"] - df["lease_commence_date"])
    df["resale_price"] = (
        5000 * df["floor_area_sqm"] * np.where(block < 15, 1, 1.4) * np.exp(0.01 * df["storey_mid"] + 0.01 * t)
        * np.exp(rng.normal(0, 0.04, n))
    )
    return df


@pytest.fixture(scope="module")
def model(sales):
    return PriceModel(**SMALL).fit(sales)


def test_price_psf_is_never_an_input():
    assert not any("psf" in f or "price" in f for f in FEATURES)


def test_predicts_at_todays_market_level(sales, model):
    old = sales[sales["t_months"] == sales["t_months"].min()]
    # prices rose 1% a month for 35 months; an old flat is priced at today's level
    ratio = (model.predict(old)["price"] / old["resale_price"]).median()
    assert ratio == pytest.approx(np.exp(0.34), rel=0.05)


def test_market_follows_half_the_recent_trend():
    level = pd.Series(np.arange(20) * 0.01)  # up 1% a month
    assert market_now(level, 20) == pytest.approx(0.18 + 0.005 * 2)
    assert market_now(level, 200) == market_now(level, 22)  # no long-term guessing


def test_higher_floor_never_lowers_the_price(sales, model):
    flat = pd.concat([sales.iloc[[0]]] * 4).assign(storey_mid=[2.0, 5.0, 8.0, 11.0])
    assert model.predict(flat)["price"].is_monotonic_increasing


def test_reasons_add_up_to_the_price(sales, model):
    flats = sales.head(50)
    np.testing.assert_allclose(model.explain(flats).sum(axis=1), model.predict(flats)["price"], rtol=1e-6)


def test_walk_forward_only_trains_on_the_past(sales, monkeypatch):
    seen = []
    original = PriceModel.fit
    monkeypatch.setattr(PriceModel, "fit", lambda self, s: seen.append(s["month"].max()) or original(self, s))
    out = walk_forward(sales, "2024-07-01", "2025-01-01", **SMALL)
    assert seen == [pd.Timestamp("2024-06-01"), pd.Timestamp("2024-09-01")]
    assert len(out) == (sales["month"] >= "2024-07-01").sum()
    result = report(out)
    assert result["model"]["mape"] < 5  # noise alone gives about 3.2
    assert 72 < result["range"]["contains_actual_pct"] < 90
    assert (out["low"] <= out["price"]).all() and (out["price"] <= out["high"]).all()


def test_save_and_load(sales, model, tmp_path):
    model.save(tmp_path / "m" / "model.joblib")
    again = PriceModel.load(tmp_path / "m" / "model.joblib")
    pd.testing.assert_frame_equal(again.predict(sales.head()), model.predict(sales.head()))


def test_finder_fills_in_the_block_facts(sales):
    finder = FlatFinder(sales)
    flat = finder.find("3", "Bedok North Avenue 1", "4 room", floor=10).iloc[0]
    assert flat["town"] == "BEDOK"
    assert flat["storey_mid"] == 11  # floors 10 to 12
    assert flat["floor_area_sqm"] == 90
    assert flat["remaining_lease_yrs"] == pytest.approx(1983 + 99 - 2024 - 11 / 12)


def test_finder_says_what_is_wrong(sales):
    finder = FlatFinder(sales)
    with pytest.raises(UnknownFlat, match="only: 4 ROOM"):
        finder.find("3", "Bedok North Ave 1", "5 ROOM", floor=2)
    with pytest.raises(UnknownFlat, match="only has 12 floors"):
        finder.find("3", "Bedok North Ave 1", "4 ROOM", floor=13)
    with pytest.raises(UnknownFlat, match="No past sales"):
        finder.find("999", "Bedok North Ave 1", "4 ROOM", floor=2)
