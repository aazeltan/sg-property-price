"""Build the clean modelling dataset in one command:

    python build_dataset.py            # full run (first geocoding pass takes ~1 hour)
    python build_dataset.py --sample 2000   # quick test on a random subset
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.download import load_resale  # noqa: E402
from sgprice.features import add_basic_features, add_building_features, add_location_features  # noqa: E402
from sgprice.geocode import fetch_mrt_stations, geocode_addresses  # noqa: E402
from sgprice.official import load_buildings  # noqa: E402

OUT_PATH = Path("data/processed/hdb_resale_features.parquet")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=int, default=None, help="use a random subset of N rows")
    args = parser.parse_args()

    df = load_resale()
    if args.sample:
        df = df.sample(args.sample, random_state=42)
    print(f"Loaded {len(df):,} transactions")

    df = add_basic_features(df)
    mrt = fetch_mrt_stations()  # quick, so do it first: any OneMap problem shows up right away
    coords = geocode_addresses(df)
    df = add_location_features(df, coords, mrt)
    df = add_building_features(df, load_buildings())

    missing = df["lat"].isna().mean()
    print(f"Addresses without coordinates: {missing:.1%}")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT_PATH, index=False)
    print(f"Saved {len(df):,} rows x {df.shape[1]} columns to {OUT_PATH}")


if __name__ == "__main__":
    main()
