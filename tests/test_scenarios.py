import numpy as np
import pandas as pd
import pytest

from sgprice.scenarios import SCENARIOS, YEARS, load_real_index, save_real_index, what_if

OUTLOOK = [{"years": 5, "mid": 600_000, "real_mid": 540_000}, {"years": 10, "mid": 720_000, "real_mid": 580_000}]


def index_growing(yearly: float) -> dict[int, float]:
    return {year: yearly * (year - 2000) for year in range(2000, 2030)}


def test_a_period_like_the_main_outlook_changes_nothing():
    for scenario in what_if(OUTLOOK, 0.01, index_growing(0.01)):
        assert [p["price"] for p in scenario["prices"]] == [600_000, 720_000]


def test_only_the_first_five_years_are_replayed():
    first = what_if(OUTLOOK, 0.01, index_growing(-0.03))[0]
    drop = np.exp(-0.04 * YEARS)
    assert first["prices"][0]["price"] == round(600_000 * drop)
    assert first["prices"][1]["price"] == round(720_000 * drop)  # same step down, then usual growth
    assert first["prices"][1]["real_price"] == round(580_000 * drop)
    assert first["past_real_growth_pct"] == round(100 * np.expm1(-0.15))


def test_saved_index_removes_inflation(sales, tmp_path):
    years = sorted(sales["year"].unique())
    flat = pd.Series(100.0, index=years)
    rising = pd.Series([100 * 1.02 ** (y - years[0]) for y in years], index=years)
    save_real_index(sales, flat, tmp_path / "a.json")
    save_real_index(sales, rising, tmp_path / "b.json")
    a, b = load_real_index(tmp_path / "a.json"), load_real_index(tmp_path / "b.json")
    span = years[-1] - years[0]
    assert (a[years[-1]] - a[years[0]]) - (b[years[-1]] - b[years[0]]) == pytest.approx(span * np.log(1.02), abs=1e-3)


def test_committed_index_covers_every_scenario():
    index = load_real_index()
    assert all({start, start + YEARS} <= index.keys() for start, _ in SCENARIOS.values())
