"""Price history by town and flat type, for the map and trend charts.

Two different measures, because each answers its own question:

- typical price: the median of actual sale prices that year.
- index: how the price of the *same flats* changed. A plain average also moves
  when the mix changes (say, many new flats sell in one year), so we compare
  sales within the same block and flat type, adjusted for floor and size.

Because the index follows the same blocks, it includes them getting older. It is
the growth an owner saw, not the growth of a flat that stays equally new.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_SALES = 20  # fewer sales than this in a year is too noisy to show
ALL_TOWNS = "ALL TOWNS"
ALL_TYPES = "ALL TYPES"
FLAT_TYPES = ["2 ROOM", "3 ROOM", "4 ROOM", "5 ROOM", "EXECUTIVE"]


def same_flat_index(sales: pd.DataFrame, min_sales: int = MIN_SALES, period: str = "year") -> pd.Series:
    """Price level of the same flats by period (a column such as year or month), from one regression:

        log(price) = block-and-type effect + period effect + b1*floor + b2*log(size)

    Returns exp(period effect), scaled so the first period is 1. Periods with too
    few sales are left out. Empty if there are not at least two usable periods.
    """
    counts = sales[period].value_counts()
    periods = sorted(counts[counts >= min_sales].index)
    s = sales[sales[period].isin(periods)]
    if len(periods) < 2:
        return pd.Series(dtype=float)

    group = s.groupby(["block", "street_name", "flat_type"], sort=False, observed=True).ngroup().to_numpy()
    y = np.log(s["resale_price"].to_numpy(dtype=float))
    when = s[period].to_numpy()
    X = np.column_stack(
        [(when == p).astype(float) for p in periods[1:]]
        + [s["storey_mid"].to_numpy(dtype=float), np.log(s["floor_area_sqm"].to_numpy(dtype=float))]
    )
    # Subtracting each block's own mean removes the block effects, which avoids
    # solving for thousands of them
    size = np.bincount(group)

    def within(v):
        return v - (np.bincount(group, weights=v) / size)[group]

    y, X = within(y), np.column_stack([within(c) for c in X.T])
    beta = np.linalg.lstsq(X.T @ X, X.T @ y, rcond=None)[0]
    return pd.Series(np.exp(np.r_[0.0, beta[: len(periods) - 1]]), index=periods)


def build_history(df: pd.DataFrame) -> pd.DataFrame:
    """One row per town, flat type and year: n sales, median price, index.

    Includes ALL TOWNS and ALL TYPES totals. Cells with too few sales are left out.
    """
    df = df[df["flat_type"].isin(FLAT_TYPES)]
    rows = []
    for town in [ALL_TOWNS, *sorted(df["town"].unique())]:
        in_town = df if town == ALL_TOWNS else df[df["town"] == town]
        for flat_type in [ALL_TYPES, *FLAT_TYPES]:
            s = in_town if flat_type == ALL_TYPES else in_town[in_town["flat_type"] == flat_type]
            index = same_flat_index(s)
            stats = s.groupby("year")["resale_price"].agg(["size", "median"])
            for year, level in index.items():
                rows.append((town, flat_type, year, *stats.loc[year], level))
    return pd.DataFrame(rows, columns=["town", "flat_type", "year", "sales", "median_price", "index"])
