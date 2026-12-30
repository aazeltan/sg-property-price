"""What if policies change? Replays of real five-year stretches, next to the main outlook.

These are not forecasts. There have been too few policy changes, always mixed with other
events, to estimate what a policy does on its own (flat supply was tested as a forecast input
and did not help). So each scenario asks something simpler: what if the market did over the next
5 years what it did over a past period, then grew as in the main outlook?
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from sgprice.history import same_flat_index

INDEX_PATH = Path(__file__).parents[2] / "reports/real_index.json"
YEARS = 5
# name -> (first year, what was going on)
SCENARIOS = {
    "Strong cooling measures and many new flats": (
        2013, "Loan limits were cut and new permanent residents had to wait 3 years to buy, while many new flats were finished."),
    "Cooling measures that did not stop prices": (
        2021, "Four rounds of measures from Dec 2021 to Aug 2024, but demand stayed strong after Covid."),
    "Shortage of new flats": (
        2007, "Few new flats were finished, and prices rose fast despite the 2008 financial crisis."),
}


def real_index(sales: pd.DataFrame, cpi: pd.Series) -> dict[int, float]:
    """Log price of the same flats by year, after inflation."""
    index = np.log(same_flat_index(sales)) - np.log(cpi)
    return {int(year): round(float(value), 5) for year, value in index.dropna().items()}


def save_real_index(sales: pd.DataFrame, cpi: pd.Series, path: Path = INDEX_PATH) -> None:
    path.write_text(json.dumps(real_index(sales, cpi), indent=1) + "\n")


def load_real_index(path: Path = INDEX_PATH) -> dict[int, float]:
    return {int(year): value for year, value in json.loads(path.read_text()).items()}


def what_if(outlook: list[dict], usual_growth: float, index: dict[int, float]) -> list[dict]:
    """Each scenario's price at the outlook's horizons (`outlook` as in PriceService.value).

    `usual_growth` is the yearly real growth the main outlook assumes. Swapping it for the
    past period's growth keeps inflation and this flat's lease ageing as they were.
    """
    out = []
    for name, (start, story) in SCENARIOS.items():
        growth = index[start + YEARS] - index[start]
        change = np.exp(growth - usual_growth * YEARS)
        out.append({
            "name": name, "period": f"{start} to {start + YEARS}", "story": story,
            "past_real_growth_pct": round(100 * float(np.expm1(growth))),
            "prices": [{"years": o["years"], "price": round(o["mid"] * change), "real_price": round(o["real_mid"] * change)}
                       for o in outlook if o["years"] >= YEARS],
        })
    return out
