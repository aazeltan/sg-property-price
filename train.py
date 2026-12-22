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

DATA_PATH = Path("data/processed/hdb_resale_features.parquet")
MODEL_PATH = Path("models/price_model.joblib")
REPORT_PATH = Path("reports/price_model.json")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-test", action="store_true")
    args = parser.parse_args()

    df = pd.read_parquet(DATA_PATH)
    if not args.skip_test:
        end = df["month"].max() + pd.DateOffset(months=1)
        scores = report(walk_forward(df, end - pd.DateOffset(months=12), end))
        REPORT_PATH.parent.mkdir(exist_ok=True)
        REPORT_PATH.write_text(json.dumps(scores, indent=1) + "\n")
        for name in ("model", "recent_sales", "linear"):
            print(f"{name:13}", scores[name])
        print("range        ", scores["range"])

    model = PriceModel().fit(df)
    model.finder = FlatFinder(df)
    model.save(MODEL_PATH)
    print(f"Saved {MODEL_PATH} ({MODEL_PATH.stat().st_size / 1e6:.0f} MB), sales up to {model.last_month:%b %Y}")


if __name__ == "__main__":
    main()
