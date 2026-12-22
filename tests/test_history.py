import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.history import ALL_TOWNS, ALL_TYPES, build_history, same_flat_index  # noqa: E402


def make_sales(growth, mix, n=400, seed=0):
    """Two blocks, one twice the price. `mix` is the share of the dear block each year."""
    rng = np.random.default_rng(seed)
    rows = []
    for year, g in growth.items():
        dear = rng.random(n) < mix[year]
        storey = rng.integers(1, 30, n)
        area = rng.uniform(80, 110, n)
        price = 200_000 * np.where(dear, 2, 1) * g * np.exp(0.005 * storey) * (area / 90) ** 0.8
        rows.append(pd.DataFrame({
            "year": year, "town": "BEDOK", "flat_type": "4 ROOM", "street_name": "AVE 1",
            "block": np.where(dear, "2", "1"), "storey_mid": storey.astype(float),
            "floor_area_sqm": area, "resale_price": price * np.exp(rng.normal(0, 0.05, n)),
        }))
    return pd.concat(rows, ignore_index=True)


def test_index_ignores_changes_in_what_was_sold():
    # prices rise 50%, but sales also shift from the cheap block to the dear one
    sales = make_sales({2000: 1.0, 2001: 1.2, 2002: 1.5}, {2000: 0.1, 2001: 0.5, 2002: 0.9})
    medians = sales.groupby("year")["resale_price"].median()
    assert medians[2002] / medians[2000] > 2.3  # the plain median is badly misled
    index = same_flat_index(sales)
    assert index[2001] == pytest.approx(1.2, rel=0.02)
    assert index[2002] == pytest.approx(1.5, rel=0.02)


def test_years_with_few_sales_are_left_out():
    sales = make_sales({2000: 1.0, 2001: 1.2, 2002: 1.5}, dict.fromkeys([2000, 2001, 2002], 0.5))
    few = pd.concat([sales[sales["year"] != 2001], sales[sales["year"] == 2001].head(5)])
    assert same_flat_index(few).index.tolist() == [2000, 2002]
    assert same_flat_index(sales[sales["year"] == 2000]).empty


def test_build_history_has_totals():
    out = build_history(make_sales({2000: 1.0, 2001: 1.2}, {2000: 0.5, 2001: 0.5}))
    assert set(out["town"]) == {ALL_TOWNS, "BEDOK"}
    assert set(out["flat_type"]) == {ALL_TYPES, "4 ROOM"}
    assert (out["sales"] == 400).all()
