"""Build the price history map as a small static website:

    python build_dataset.py   # once, makes the processed data
    python build_map.py       # writes data/processed/price_map/index.html
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.history import build_history  # noqa: E402
from sgprice.mapdata import build_map_data  # noqa: E402
from sgprice.official import load_cpi, load_planning_areas  # noqa: E402

DATA_PATH = Path("data/processed/hdb_resale_features.parquet")
PAGE = Path(__file__).parent / "src/sgprice/web/price_map.html"
OUT_DIR = Path("data/processed/price_map")


def main() -> None:
    df = pd.read_parquet(DATA_PATH)
    data = build_map_data(df, build_history(df), load_cpi(), load_planning_areas())
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(PAGE, OUT_DIR / "index.html")
    # A script file rather than JSON, so the page also works opened straight from disk
    text = "window.HDB = " + json.dumps(data, separators=(",", ":")) + ";\n"
    (OUT_DIR / "data.js").write_text(text)
    print(f"Saved the map to {OUT_DIR / 'index.html'} ({len(data['blocks']):,} blocks, {len(text) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
