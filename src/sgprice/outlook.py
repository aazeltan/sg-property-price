"""What might a flat be worth in 5 and 10 years? Low, middle and high, never one number.

future price = today's price x market growth x this flat ageing faster or slower than most

The market index follows the same blocks over time, so its growth already includes
flats getting older. Subtracting the full cost of ageing would count it twice, so
only the difference from the average flat is applied.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from sgprice.history import same_flat_index

HORIZONS = (5, 10)
Z80 = 1.2816  # a normal bell curve has 80% of outcomes within this many standard deviations
HALF_LIFE = 10  # a market year this many years ago counts half as much
KEEP_GROWTH = 0.5  # share of past real growth assumed to continue; growing faster than prices for ever is unlikely
INFLATION_YEARS = 20

LEASE_KNOTS = [0, 40, 50, 60, 70, 80, 90, 99]
LEASE_FIT_YEARS = 3
MIN_SALES = 500  # a lease band needs this many sales to get its own estimate
DISCOUNT_RATE = 0.035


def lease_curve(sales: pd.DataFrame) -> np.ndarray:
    """Log value of a lease with 0..99 years left. Only differences matter.

    Compares recent sales of the same flat type in the same 1 km square and year. Few flats
    have under 40 years left, so there we use at least the loss from standard finance
    theory: a lease is worth its discounted future years of use.
    """
    s = sales[(sales["year"] > sales["year"].max() - LEASE_FIT_YEARS) & sales["lat"].notna()]
    lease = s["remaining_lease_yrs"].to_numpy(dtype=float)
    steps = list(zip(LEASE_KNOTS[:-1], LEASE_KNOTS[1:]))
    used = [(a, b) for a, b in steps if ((lease > a) & (lease <= b)).sum() >= MIN_SALES]

    cell = s.groupby([(s["lat"] * 111).round(), (s["lon"] * 111).round(), "flat_type", "year"], observed=True).ngroup()
    cell = cell.to_numpy()
    size = np.bincount(cell)

    def within(v):
        return v - (np.bincount(cell, weights=v) / size)[cell]

    columns = [np.clip(lease - a, 0, b - a) for a, b in used]
    columns += [s["dist_mrt_km"], s["storey_mid"], np.log(s["floor_area_sqm"])]
    X = np.column_stack([within(np.asarray(c, dtype=float)) for c in columns])
    beta = np.linalg.lstsq(X.T @ X, X.T @ within(np.log(s["resale_price"].to_numpy(dtype=float))), rcond=None)[0]
    # Each lost year hurts at least as much as the one before, as finance theory says.
    # Without this, noise can make old flats look like they age more slowly than new ones.
    sales_in_band = [((lease > a) & (lease <= b)).sum() for a, b in used]
    from sklearn.isotonic import IsotonicRegression  # only for training: the live website does without scikit-learn

    rule = IsotonicRegression(increasing=False, y_min=0)
    slopes = rule.fit_transform(np.arange(len(used)), beta[: len(used)], sample_weight=sales_in_band)
    slope = dict(zip(used, slopes))

    loss = np.empty(99)  # loss[i]: going from i+1 to i years left
    for i in range(99):
        band = next((a, b) for a, b in steps if a <= i < b)
        nearest = min(used, key=lambda u: abs(u[0] - band[0]))
        loss[i] = slope[nearest]
        if i < LEASE_KNOTS[1]:
            loss[i] = max(loss[i], DISCOUNT_RATE / ((1 + DISCOUNT_RATE) ** (i + 1) - 1))
    return np.r_[0, np.cumsum(loss)]


class Outlook:
    """Fit on sales and yearly consumer prices up to now, then look ahead."""

    def fit(self, sales: pd.DataFrame, cpi: pd.Series) -> Outlook:
        now = int(sales["year"].max())
        log_cpi = np.log(cpi.loc[:now])
        self.inflation = float((log_cpi.iloc[-1] - log_cpi.iloc[-1 - INFLATION_YEARS]) / INFLATION_YEARS)

        real = np.log(same_flat_index(sales)) - log_cpi
        change = real.dropna().diff().dropna()
        weight = 0.5 ** ((now - change.index.to_numpy()) / HALF_LIFE)
        mean = np.average(change, weights=weight)
        gap = (change - mean).to_numpy()
        variance = np.average(gap**2, weights=weight)
        # Good years follow good years, so swings build up over time
        carry = float(np.clip((gap[1:] * gap[:-1]).sum() / (gap**2).sum(), 0, 0.7))
        self.real_growth = KEEP_GROWTH * float(mean)
        self.market_sd = {
            h: float(np.sqrt(variance * (h + 2 * sum((h - k) * carry**k for k in range(1, h))))) for h in HORIZONS
        }

        self.curve = lease_curve(sales)
        leases = sales.loc[sales["year"] == now, "remaining_lease_yrs"].dropna()
        self.usual_ageing = {h: float(self.ageing(leases, h).mean()) for h in HORIZONS}
        self.flat_sd = {h: self._flat_spread(sales, now, h) for h in HORIZONS}
        return self

    def ageing(self, lease_years, years: int) -> np.ndarray:
        """Log value lost as the lease runs down over `years`."""
        lease = np.asarray(lease_years, dtype=float)
        value = lambda left: np.interp(left, range(100), self.curve)  # noqa: E731
        return value(lease) - value(lease - years)

    def _flat_spread(self, sales: pd.DataFrame, now: int, years: int) -> float:
        """How differently single blocks grew from the average over the last `years`."""
        growth = block_growth(sales, now - years, years, min_sales=3)["growth"]
        return float(growth.std()) if len(growth) > 30 else 0.1

    def growth(self, lease_years, years: int) -> pd.DataFrame:
        """Log growth of flats with these leases: middle, spread, and what drives it."""
        lost = self.ageing(lease_years, years)
        usual = self.usual_ageing[years]
        inflation = self.inflation * years
        market = self.real_growth * years + usual  # as if no flat got older
        return pd.DataFrame({
            "inflation": inflation, "market": market, "ageing": -lost, "mid": inflation + market - lost,
            "sd": np.hypot(self.market_sd[years], self.flat_sd[years]),
        })

    def forecast(self, flats: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
        """One row per flat and horizon. `prices` is PriceModel.predict's table.

        `real_` columns are in today's money. The three effects add up to mid - today.
        """
        out = []
        today = prices["price"].to_numpy()
        price_sd = np.log(prices["high"] / prices["low"]).to_numpy() / (2 * Z80)
        for h in HORIZONS:
            g = self.growth(flats["remaining_lease_yrs"], h)
            spread = Z80 * np.hypot(g["sd"], price_sd)
            table = pd.DataFrame({
                "years": h, "low": today * np.exp(g["mid"] - spread), "mid": today * np.exp(g["mid"]),
                "high": today * np.exp(g["mid"] + spread), "lease_then": flats["remaining_lease_yrs"].to_numpy() - h,
            })
            for name in ("low", "mid", "high"):
                table[f"real_{name}"] = table[name] / np.exp(g["inflation"])
            # logs to dollars that add up exactly, as in PriceModel.explain
            per_log = today * np.where(g["mid"].abs() > 1e-9, np.expm1(g["mid"]) / g["mid"].where(g["mid"].abs() > 1e-9, 1), 1)
            for name in ("inflation", "market", "ageing"):
                table[f"{name}_effect"] = g[name] * per_log
            out.append(table.set_index(flats.index))
        return pd.concat(out)


def block_growth(sales: pd.DataFrame, start: int, years: int, min_sales: int = 1) -> pd.DataFrame:
    """Log growth in average price per sqm of each block and flat type between two years."""
    keys = ["block", "street_name", "flat_type"]
    s = sales[sales["year"].isin([start, start + years])]
    s = s.assign(log_psm=np.log(s["resale_price"] / s["floor_area_sqm"]))
    cells = s.groupby([*keys, "year"], observed=True).agg(
        value=("log_psm", "mean"), n=("log_psm", "size"), lease=("remaining_lease_yrs", "mean")
    ).reset_index()
    cells = cells[cells["n"] >= min_sales]
    first, last = cells[cells["year"] == start], cells[cells["year"] == start + years]
    both = first.merge(last, on=keys, suffixes=("", "_later"))
    return both.assign(growth=both["value_later"] - both["value"])


def backtest(sales: pd.DataFrame, cpi: pd.Series, first_year: int = 2001) -> list[dict]:
    """Stand in each past year, forecast with only what was known, compare with what happened."""
    last = int(sales["year"].max())
    rows = []
    for start in range(first_year, last - min(HORIZONS) + 1):
        outlook = Outlook().fit(sales[sales["year"] <= start], cpi.loc[:start])
        for h in HORIZONS:
            if start + h > last:
                continue
            seen = block_growth(sales, start, h, min_sales=3)
            g = outlook.growth(seen["lease"], h)
            gap, spread = seen["growth"] - g["mid"], Z80 * g["sd"]
            rows.append({
                "start": start, "years": h, "blocks": len(seen),
                "forecast_pct": [round(float(np.expm1(v)) * 100) for v in
                                 (g["mid"].mean() - spread.mean(), g["mid"].mean(), g["mid"].mean() + spread.mean())],
                "actual_pct": round(float(np.expm1(seen["growth"].mean())) * 100),
                "blocks_inside_pct": round(float((gap.abs() <= spread).mean()) * 100),
            })
    return rows
