import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.outlook import HORIZONS, Outlook, backtest  # noqa: E402

CPI = pd.Series(1.02 ** np.arange(50.0), index=range(1980, 2030))


@pytest.fixture(scope="module")
def sales():
    """25 years of made-up sales: 3% growth a year, and a lease year is worth 1%."""
    rng = np.random.default_rng(0)
    n = 40000
    year = rng.integers(2000, 2025, n)
    block = rng.integers(0, 200, n)
    lease = 99.0 - (year - (1975 + block % 25))
    return pd.DataFrame({
        "year": year, "block": block.astype(str), "street_name": "A", "flat_type": "4 ROOM", "lat": 1.3, "lon": 103.8,
        "dist_mrt_km": 0.5, "storey_mid": 5.0, "floor_area_sqm": 90.0, "remaining_lease_yrs": lease,
        "resale_price": 3e5 * np.exp(0.03 * (year - 2000) + 0.01 * (lease - 99) + rng.normal(0, 0.03, n)),
    })


@pytest.fixture(scope="module")
def outlook(sales):
    return Outlook().fit(sales, CPI)


def forecast(outlook, leases):
    flats = pd.DataFrame({"remaining_lease_yrs": leases})
    prices = pd.DataFrame({"price": 500000.0, "low": 475000.0, "high": 525000.0}, index=flats.index)
    return outlook.forecast(flats, prices)


def test_learns_the_value_of_a_lease_year(outlook):
    assert outlook.ageing(80, 10) == pytest.approx(0.10, abs=0.01)


def test_ageing_is_not_counted_twice(outlook):
    # The same flats grew 3% - 1% ageing = 2% a year, equal to inflation. An average
    # flat should therefore keep up with inflation, not fall 1% a year behind it.
    middle = forecast(outlook, [75.0]).query("years == 10")["real_mid"].iloc[0]
    assert middle == pytest.approx(500000, rel=0.03)


def test_shorter_lease_grows_less(outlook):
    ten = forecast(outlook, [30.0, 45.0, 90.0]).query("years == 10")["mid"]
    assert ten.is_monotonic_increasing and ten.iloc[0] < ten.iloc[2]


def test_effects_add_up_and_ranges_are_ordered_and_widen(outlook):
    f = forecast(outlook, [60.0, 80.0])
    np.testing.assert_allclose(500000 + f["inflation_effect"] + f["market_effect"] + f["ageing_effect"], f["mid"])
    assert ((f["low"] < f["mid"]) & (f["mid"] < f["high"])).all()
    width = (f["high"] / f["low"]).groupby(f["years"]).mean()
    assert width[HORIZONS[1]] > width[HORIZONS[0]]


def test_backtest_only_uses_the_past(sales, monkeypatch):
    seen = []
    original = Outlook.fit
    monkeypatch.setattr(
        Outlook, "fit", lambda self, s, c: seen.append((s["year"].max(), c.index.max())) or original(self, s, c)
    )
    rows = backtest(sales, CPI, first_year=2018)
    assert seen == [(2018, 2018), (2019, 2019)]
    assert [(r["start"], r["years"]) for r in rows] == [(2018, 5), (2019, 5)]
