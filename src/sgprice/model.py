"""Predict what an HDB flat would sell for today, with a range and reasons.

How it works:

1. Work out how the whole market moved each month (`same_flat_index`).
2. Divide that out, so a 2018 sale and a 2026 sale are on the same footing.
3. LightGBM learns what a flat is worth relative to the market.
4. Multiply by today's market level, estimated from the last few months.

Tree models cannot predict above the prices they were trained on, so keeping the
market separate matters when prices keep rising. It also gives the 5 and 10 year
outlook a clean place to plug in market scenarios later.
"""
from __future__ import annotations

from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from sgprice.history import same_flat_index

TRAIN_FROM_YEAR = 2017
CALIBRATION_MONTHS = 3
MAX_MONTHS_AHEAD = 3  # beyond this, use the long-term outlook instead
RANGE = 0.80  # the range should contain the real price this often

CATEGORICAL = ["town", "flat_type", "flat_model"]
NUMERIC = ["floor_area_sqm", "storey_mid", "remaining_lease_yrs", "lat", "lon", "dist_cbd_km", "dist_mrt_km", "max_floor"]
# t_months lets the model give recent sales their own level. price_psf must never be here.
FEATURES = CATEGORICAL + NUMERIC + ["t_months"]
# All else equal, these can only push the price up
INCREASING = {"floor_area_sqm", "storey_mid", "remaining_lease_yrs"}

REASONS = {
    "Location": ["town", "lat", "lon", "dist_cbd_km"],
    "Distance to MRT": ["dist_mrt_km"],
    "Size and flat type": ["floor_area_sqm", "flat_type"],
    "Floor level": ["storey_mid", "max_floor"],
    "Remaining lease": ["remaining_lease_yrs"],
    "Flat model": ["flat_model"],
    "Recent demand": ["t_months"],  # flats like this gaining or losing on the market lately
}

PARAMS = dict(
    n_estimators=1000, learning_rate=0.04, num_leaves=255, min_child_samples=30,
    subsample=0.8, subsample_freq=1, colsample_bytree=0.5, random_state=0, verbose=-1,
)


def market_now(level: pd.Series, months: pd.Series | int) -> pd.Series | float:
    """Expected log market level in `months`, given the monthly levels known so far.

    Starts from the average of the last 3 months, since one month alone is noisy.
    That average is already a month or more old, so it also follows half of the
    last 6 months' trend: following all of it overshoots when the market turns.
    """
    last = level.index[-1]
    recent = level.iloc[-3:].mean()
    trend = (recent - level.iloc[-9:-6].mean()) / 6 if len(level) >= 9 else 0.0
    ahead = np.minimum(months - last, MAX_MONTHS_AHEAD) + 1  # +1: the average sits one month back
    return recent + 0.5 * trend * ahead


class PriceModel:
    """Fit on past sales, then predict at today's market level."""

    def __init__(self, **params):
        self.params = {**PARAMS, **params}

    def fit(self, sales: pd.DataFrame) -> PriceModel:
        sales = sales[sales["year"] >= TRAIN_FROM_YEAR]
        self.categories = {c: sorted(sales[c].astype(str).unique()) for c in CATEGORICAL}
        self.last_month = sales["month"].max()
        self.t_now = int(sales["t_months"].max())

        level = np.log(same_flat_index(sales, period="t_months"))
        self.level = level.reindex(range(int(sales["t_months"].min()), self.t_now + 1)).ffill().bfill()
        y = np.log(sales["resale_price"]) - sales["t_months"].map(self.level)

        X = self._inputs(sales)
        self.point = self._train(X, y, objective="regression")
        # The average flat's price must not depend on which flat is asked about
        sample = X.tail(5000).assign(t_months=self.t_now)
        self.usual_demand = float(self.point.booster_.predict(sample, pred_contrib=True)[:, FEATURES.index("t_months")].mean())

        # Range: learn the low and high ends without the latest months, then use those
        # months to see how much wider it must be to hold up on sales it never saw
        # (conformalised quantile regression). The market level is frozen before those
        # months too, so the range also covers the market moving after training.
        recent = (sales["t_months"] > self.t_now - CALIBRATION_MONTHS).to_numpy()
        tail = (1 - RANGE) / 2
        self.low, self.high = (
            self._train(X[~recent], y[~recent], objective="quantile", alpha=a) for a in (tail, 1 - tail)
        )
        known = self.level[self.level.index <= self.t_now - CALIBRATION_MONTHS]
        actual = (np.log(sales["resale_price"]) - market_now(known, sales["t_months"]))[recent]
        miss = np.maximum(self.low.booster_.predict(X[recent]) - actual, actual - self.high.booster_.predict(X[recent]))
        self.widen = float(np.quantile(miss, RANGE))
        return self

    def _train(self, X, y, **objective):
        params = {**self.params, **objective}
        if objective["objective"] == "regression":  # LightGBM handles these poorly for quantiles
            params["monotone_constraints"] = [int(f in INCREASING) for f in FEATURES]
        return lgb.LGBMRegressor(**params).fit(X, y)

    def _inputs(self, flats: pd.DataFrame) -> pd.DataFrame:
        X = flats[CATEGORICAL + NUMERIC].copy()
        for c in CATEGORICAL:  # unknown values become missing, which LightGBM accepts
            X[c] = pd.Categorical(X[c].astype(str), categories=self.categories[c])
        X["t_months"] = flats["t_months"] if "t_months" in flats else self.t_now
        return X[FEATURES]

    def market(self, months: pd.Series | None = None):
        """Log market level in the given months (t_months), or in the latest month."""
        return market_now(self.level, self.t_now if months is None else months)

    # `booster_` is LightGBM itself. The wrapper around it, used for training, needs scikit-learn
    def predict(self, flats: pd.DataFrame, months: pd.Series | None = None) -> pd.DataFrame:
        """Price with a low and high end, today or in `months` (t_months) just after."""
        X = self._inputs(flats.drop(columns="t_months", errors="ignore"))
        mid = self.point.booster_.predict(X)
        # the range always contains the prediction itself
        low = np.minimum(self.low.booster_.predict(X) - self.widen, mid)
        high = np.maximum(self.high.booster_.predict(X) + self.widen, mid)
        out = np.exp(np.column_stack([mid, low, high]) + np.reshape(self.market(months), (-1, 1)))
        return pd.DataFrame(out, columns=["price", "low", "high"], index=flats.index)

    def explain(self, flats: pd.DataFrame) -> pd.DataFrame:
        """Dollar effect of each reason. `average flat` plus all reasons equals the price.

        These are SHAP values: how much each feature moved this prediction away
        from the average flat. They describe the model, they do not prove cause.
        """
        X = self._inputs(flats.drop(columns="t_months", errors="ignore"))
        shap = pd.DataFrame(self.point.booster_.predict(X, pred_contrib=True), columns=[*FEATURES, "base"], index=flats.index)
        base = np.exp(shap["base"] + self.usual_demand + self.market())
        shap["t_months"] -= self.usual_demand
        logs = pd.DataFrame({name: shap[cols].sum(axis=1) for name, cols in REASONS.items()})
        total = logs.sum(axis=1)
        # The model works in logs, so effects multiply. This factor (the logarithmic
        # mean) turns them into dollars that add up exactly.
        per_log = base * np.where(total.abs() > 1e-9, np.expm1(total) / total.where(total.abs() > 1e-9, 1), 1.0)
        dollars = logs.mul(per_log, axis=0)
        dollars.insert(0, "average flat", base)
        return dollars

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path, compress=("xz", 6))  # a third smaller than the default, for git

    @staticmethod
    def load(path: Path) -> PriceModel:
        """Only load files you made yourself: joblib files can run code."""
        return joblib.load(path)
