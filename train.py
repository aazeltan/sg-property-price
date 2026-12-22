"""Train the price model:

    python train.py              # test on the latest year, then train on everything
    python train.py --skip-test  # only train the final model
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.evaluate import report, walk_forward  # noqa: E402
from sgprice.flats import FlatFinder  # noqa: E402
from sgprice.model import PriceModel  # noqa: E402
from sgprice.official import load_buildings, load_cpi  # noqa: E402
from sgprice.outlook import Outlook, backtest  # noqa: E402
from sgprice.scenarios import save_real_index  # noqa: E402
from sgprice.service import MODEL_PATH, PriceService  # noqa: E402

DATA_PATH = Path("data/processed/hdb_resale_features.parquet")
REPORT_PATH = Path("reports/price_model.json")
OUTLOOK_REPORT_PATH = Path("reports/outlook.json")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-test", action="store_true")
    args = parser.parse_args()

    df = pd.read_parquet(DATA_PATH)
    cpi = load_cpi()
    if not args.skip_test:
        end = df["month"].max() + pd.DateOffset(months=1)
        scores = report(walk_forward(df, end - pd.DateOffset(months=12), end))
        REPORT_PATH.parent.mkdir(exist_ok=True)
        REPORT_PATH.write_text(json.dumps(scores, indent=1) + "\n")
        for name in ("model", "recent_sales", "linear"):
            print(f"{name:13}", scores[name])
        print("range        ", scores["range"])

        rows = backtest(df, cpi)
        OUTLOOK_REPORT_PATH.write_text("[\n" + ",\n".join(" " + json.dumps(r) for r in rows) + "\n]\n")
        for years in sorted({r["years"] for r in rows}):
            inside = [r["forecast_pct"][0] <= r["actual_pct"] <= r["forecast_pct"][2] for r in rows if r["years"] == years]
            print(f"{years}-year outlook: actual growth inside the range from {sum(inside)} of {len(inside)} starting years")

    save_real_index(df, cpi)
    model = PriceModel().fit(df)
    service = PriceService(model, Outlook().fit(df, cpi), FlatFinder(df, load_buildings()), df)
    service.save(MODEL_PATH)
    print(f"Saved {MODEL_PATH} ({MODEL_PATH.stat().st_size / 1e6:.0f} MB), sales up to {model.last_month:%b %Y}")


if __name__ == "__main__":
    main()
