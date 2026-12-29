"""Made-up sales shared by the model and app tests."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parents[1] / "src")]


def _make_sales() -> pd.DataFrame:
    """Three years of sales where the true pricing rule is known."""
    rng = np.random.default_rng(0)
    n = 9000
    t = rng.integers(0, 36, n)
    block = rng.integers(0, 30, n)
    month = pd.Timestamp("2022-01-01") + pd.to_timedelta(0, "D")
    df = pd.DataFrame({
        "month": [month + pd.DateOffset(months=int(k)) for k in t],
        "block": block.astype(str), "street_name": "BEDOK NTH AVE 1",
        "town": np.where(block < 15, "BEDOK", "BISHAN"), "flat_type": np.where(block % 2, "4 ROOM", "5 ROOM"),
        "flat_model": "Model A", "storey_range": "04 TO 06", "floor_area_sqm": np.where(block % 2, 90.0, 115.0) + rng.integers(-3, 4, n),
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


@pytest.fixture(scope="session")
def sales():
    return _make_sales()


@pytest.fixture(scope="session")
def model(sales):
    from sgprice.model import PriceModel

    return PriceModel(n_estimators=80, num_leaves=15, n_jobs=2).fit(sales)


@pytest.fixture(scope="session")
def buildings():
    """The 30 blocks with sales, one new block, one of rental flats, one on a new street."""
    road = "BEDOK NORTH AVENUE 1"
    old = [(str(b), road, 12.0, 1979 + b, ("4 ROOM",) if b % 2 else ("5 ROOM",)) for b in range(30)]
    new = [("3A", road, 20.0, 2020, ("4 ROOM", "3 ROOM")), ("90", road, 10.0, 1980, ()), ("1", "NEW STREET", 9.0, 2021, ("4 ROOM",))]
    return pd.DataFrame(old + new, columns=["block", "road", "max_floor", "year_built", "flat_types"])


@pytest.fixture(scope="session")
def finder(sales, buildings):
    from sgprice.flats import FlatFinder

    return FlatFinder(sales, buildings)


@pytest.fixture(scope="session")
def service(sales, finder, model):
    from sgprice.outlook import Outlook
    from sgprice.service import PriceService

    outlook = Outlook()
    outlook.inflation, outlook.real_growth = 0.02, 0.01
    outlook.market_sd, outlook.flat_sd, outlook.usual_ageing = {5: 0.2, 10: 0.3}, {5: 0.1, 10: 0.1}, {5: 0.05, 10: 0.1}
    outlook.curve = np.arange(100) * 0.01
    return PriceService(model, outlook, finder, sales)
