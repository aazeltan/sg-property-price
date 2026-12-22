"""Load HDB resale transactions from data.gov.sg (1990 onwards).

Put every resale CSV you download into data/raw/resale/. They are combined
automatically. The five files in the HDB "Resale Flat Prices" collection
(https://data.gov.sg/dataset/resale-flat-prices) are:

    1990 - 1999                 (dated by approval date)
    2000 - Feb 2012             (dated by approval date)
    Mar 2012 - Dec 2014         (dated by registration date)
    Jan 2015 - Dec 2016         (registration date, adds remaining_lease)
    Jan 2017 onwards            (registration date, remaining_lease as text)

If no files are present, the Jan 2017 onwards file is downloaded through the
data.gov.sg API.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pandas as pd
import requests

LATEST_DATASET_ID = "d_8b84c4ee58e3cfc0ece0d773c8ca6abc"  # Jan 2017 onwards
API_BASE = "https://api-open.data.gov.sg/v1/public/api/datasets"
RAW_DIR = Path("data/raw/resale")
# Before Mar 2012, HDB dates transactions by approval date; after, by registration date
REGISTRATION_DATE_FROM = pd.Timestamp("2012-03-01")


def _get_download_url(dataset_id: str, max_polls: int = 10) -> str:
    """Ask data.gov.sg to prepare the file, then poll until a URL is ready."""
    requests.get(f"{API_BASE}/{dataset_id}/initiate-download", timeout=30).raise_for_status()
    for _ in range(max_polls):
        resp = requests.get(f"{API_BASE}/{dataset_id}/poll-download", timeout=30)
        resp.raise_for_status()
        url = resp.json().get("data", {}).get("url")
        if url:
            return url
        time.sleep(3)
    raise TimeoutError("data.gov.sg did not return a download URL in time")


def ensure_resale_files(raw_dir: Path = RAW_DIR) -> list[Path]:
    """Return the resale CSVs in raw_dir, downloading the latest file if there are none."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(raw_dir.glob("*.csv"))
    if files:
        return files
    print("No CSVs found, downloading Jan 2017 onwards from data.gov.sg ...")
    resp = requests.get(_get_download_url(LATEST_DATASET_ID), timeout=120)
    resp.raise_for_status()
    path = raw_dir / "resale_2017_onwards.csv"
    path.write_bytes(resp.content)
    return [path]


def load_resale(files: list[Path] | None = None) -> pd.DataFrame:
    """Combine all resale CSVs into one table with consistent columns."""
    files = files or ensure_resale_files()
    frames, seen_hashes, ranges = [], set(), []
    for f in files:
        digest = hashlib.md5(f.read_bytes()).hexdigest()
        if digest in seen_hashes:
            print(f"  {f.name}: skipped, identical to another file")
            continue
        seen_hashes.add(digest)
        df = pd.read_csv(f, dtype={"block": str})
        lo, hi = df["month"].min(), df["month"].max()
        print(f"  {f.name}: {len(df):,} rows, {lo} to {hi}")
        for other, (olo, ohi) in ranges:
            if lo <= ohi and olo <= hi:
                print(f"  WARNING: {f.name} overlaps {other} in time; check for double counting")
        ranges.append((f.name, (lo, hi)))
        frames.append(df)
    # Exact duplicate rows are NOT dropped: identical flats in the same block
    # can genuinely sell in the same month at the same price.
    df = pd.concat(frames, ignore_index=True)

    # older files have no remaining_lease column; it gets filled in features.py
    if "remaining_lease" not in df:
        df["remaining_lease"] = pd.NA
    # 2015-16 has whole years (70), 2017+ has text ("61 years 04 months"). Parquet
    # rejects mixed types, so store the raw value as text; features.py parses both.
    df["remaining_lease"] = df["remaining_lease"].astype("string")
    for col in ("town", "flat_type", "street_name", "flat_model"):
        df[col] = df[col].astype(str).str.strip().str.upper()

    month = pd.to_datetime(df["month"])
    df["date_basis"] = (month >= REGISTRATION_DATE_FROM).map({True: "registration", False: "approval"})
    return df.sort_values("month", ignore_index=True)
