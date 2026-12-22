"""Score the model the way it would really be used: train on the past, predict the future."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from sgprice.model import CATEGORICAL, TRAIN_FROM_YEAR, PriceModel


def recent_sales_baseline(train: pd.DataFrame, test: pd.DataFrame, model: PriceModel) -> np.ndarray:
    """What a careful buyer does by hand: average price per sqm of the same flat type in
    the same block over the last 2 years, adjusted for the market. Falls back to the
    street, then the town, when the block has no recent sale."""
    recent = train[train["t_months"] > model.t_now - 24]
    per_sqm = np.log(recent["resale_price"] / recent["floor_area_sqm"]) - recent["t_months"].map(model.level)
    guess = pd.Series(np.nan, index=test.index)
    for keys in (["block", "street_name", "flat_type"], ["street_name", "flat_type"], ["town", "flat_type"], ["town"]):
        means = per_sqm.groupby([recent[k].astype(str) for k in keys]).mean().rename("mean").reset_index()
        found = test[keys].astype(str).merge(means, on=keys, how="left")["mean"].to_numpy()
        guess = guess.fillna(pd.Series(found, index=test.index))
    return np.exp(guess + model.market(test["t_months"])).to_numpy() * test["floor_area_sqm"].to_numpy()


def linear_baseline(train: pd.DataFrame, test: pd.DataFrame, model: PriceModel) -> np.ndarray:
    """Ridge regression on the same information."""
    train = train[train["year"] >= TRAIN_FROM_YEAR]
    numeric = ["log_area", "storey_mid", "remaining_lease_yrs", "dist_cbd_km", "dist_mrt_km"]
    prepare = lambda d: d.assign(log_area=np.log(d["floor_area_sqm"]))  # noqa: E731
    columns = make_column_transformer(
        (OneHotEncoder(handle_unknown="ignore"), CATEGORICAL), (StandardScaler(), numeric)
    )
    y = np.log(train["resale_price"]) - train["t_months"].map(model.level)
    fitted = make_pipeline(columns, Ridge(1.0)).fit(prepare(train), y)
    return np.exp(fitted.predict(prepare(test)) + model.market(test["t_months"]))


def walk_forward(sales: pd.DataFrame, start: str, end: str, step_months: int = 3, **params) -> pd.DataFrame:
    """Retrain every `step_months` on everything before that date, predict the months after.

    Returns one row per test sale, with predictions from the model and baselines.
    """
    parts = []
    cutoff, end = pd.Timestamp(start), pd.Timestamp(end)
    while cutoff < end:
        stop = min(cutoff + pd.DateOffset(months=step_months), end)
        train = sales[sales["month"] < cutoff]
        test = sales[(sales["month"] >= cutoff) & (sales["month"] < stop)]
        model = PriceModel(**params).fit(train)
        parts.append(test.join(model.predict(test, test["t_months"])).assign(
            recent_sales=recent_sales_baseline(train, test, model), linear=linear_baseline(train, test, model),
        ))
        cutoff = stop
    return pd.concat(parts)


def score(actual: pd.Series, predicted) -> dict:
    error = np.asarray(predicted) - actual.to_numpy()
    pct = np.abs(error) / actual.to_numpy() * 100
    return {
        "mae": round(float(np.abs(error).mean())),  # average miss in dollars
        "mape": round(float(pct.mean()), 2),  # average miss in percent
        "median_pct": round(float(np.median(pct)), 2),
        "within_5pct": round(float((pct <= 5).mean() * 100), 1),
        "within_10pct": round(float((pct <= 10).mean() * 100), 1),
        "bias_pct": round(float((error / actual.to_numpy()).mean() * 100), 2),  # above 0 = too high
    }


def report(results: pd.DataFrame) -> dict:
    actual = results["resale_price"]
    inside = actual.between(results["low"], results["high"])
    groups = {"flat_type": results["flat_type"], "town": results["town"], "month": results["month"].dt.strftime("%Y-%m")}
    return {
        "sales": len(results),
        "period": [results["month"].min().strftime("%Y-%m"), results["month"].max().strftime("%Y-%m")],
        "model": score(actual, results["price"]),
        "recent_sales": score(actual, results["recent_sales"]),
        "linear": score(actual, results["linear"]),
        "range": {
            "contains_actual_pct": round(float(inside.mean() * 100), 1),
            "typical_width_pct": round(float(((results["high"] - results["low"]) / results["price"]).median() * 100), 1),
        },
        "by": {
            name: {str(k): {"sales": len(g), **score(g["resale_price"], g["price"]),
                            "range_contains_pct": round(float(inside[g.index].mean() * 100), 1)}
                   for k, g in results.groupby(key.astype(str))}
            for name, key in groups.items()
        },
    }
