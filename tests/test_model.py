import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.evaluate import report, walk_forward  # noqa: E402
from sgprice.model import FEATURES, PriceModel, market_now  # noqa: E402

SMALL = dict(n_estimators=80, num_leaves=15, n_jobs=2)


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
    reasons = model.explain(flats)
    np.testing.assert_allclose(reasons.sum(axis=1), model.predict(flats)["price"], rtol=1e-6)
    np.testing.assert_allclose(reasons["average flat"], reasons["average flat"].iloc[0])  # same start for every flat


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
