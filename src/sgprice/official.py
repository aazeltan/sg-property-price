"""Official reference data from data.gov.sg: price indexes and map boundaries.

Files are downloaded once into data/raw/official/. Delete one to refresh it.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import requests

from sgprice.download import _get_download_url
from sgprice.geocode import normalise_road

OFFICIAL_DIR = Path("data/raw/official")
DATASETS = {
    "hdb_resale_index.csv": "d_14f63e595975691e7c24a27ae4c07c79",  # quarterly, 1Q2009 = 100
    "cpi_quarterly.csv": "d_8a55e3045aa0425b2309f1810a90cf45",  # 2024 = 100
    "hdb_buildings.csv": "d_17f5382f26140b1fdae0ba2ef6239d2f",  # number of floors per block
    "planning_areas.geojson": "d_4765db0e87b9c86336792efe8a1f7a66",  # URA Master Plan 2019
}


def _ensure(name: str, folder: Path = OFFICIAL_DIR) -> Path:
    path = folder / name
    if not path.exists():
        resp = requests.get(_get_download_url(DATASETS[name]), timeout=120)
        resp.raise_for_status()
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
    return path


def yearly_mean(quarterly: pd.Series) -> pd.Series:
    """Average quarters into years. Index labels look like '1990-Q1' or '1990 1Q'."""
    years = quarterly.index.astype(str).str.strip().str[:4].astype(int)
    return quarterly.groupby(years).mean()


def load_hdb_index(folder: Path = OFFICIAL_DIR) -> pd.Series:
    """HDB's own resale price index, averaged by year."""
    return yearly_mean(pd.read_csv(_ensure("hdb_resale_index.csv", folder)).set_index("quarter")["index"])


def load_cpi(folder: Path = OFFICIAL_DIR) -> pd.Series:
    """Consumer price index (all items), averaged by year. The latest year may be partial."""
    wide = pd.read_csv(_ensure("cpi_quarterly.csv", folder)).set_index("DataSeries")
    wide.index = wide.index.str.strip()
    return yearly_mean(pd.to_numeric(wide.loc["All Items"], errors="coerce").dropna())


UNIT_COLUMNS = {
    "1room_sold": "1 ROOM", "2room_sold": "2 ROOM", "3room_sold": "3 ROOM", "4room_sold": "4 ROOM",
    "5room_sold": "5 ROOM", "exec_sold": "EXECUTIVE", "multigen_sold": "MULTI GENERATION",
}


def load_buildings(folder: Path = OFFICIAL_DIR) -> pd.DataFrame:
    """One row per HDB block standing today: floors, year built, flat types sold to owners."""
    raw = pd.read_csv(_ensure("hdb_buildings.csv", folder), dtype={"blk_no": str})
    return pd.DataFrame({
        "block": raw["blk_no"],
        "road": raw["street"].map(normalise_road),
        "max_floor": raw["max_floor_lvl"].astype(float),
        "year_built": raw["year_completed"].astype(int),
        "flat_types": [tuple(t for c, t in UNIT_COLUMNS.items() if row.get(c, 0) > 0) for row in raw.to_dict("records")],
    })


def load_planning_areas(folder: Path = OFFICIAL_DIR) -> dict:
    return json.loads(_ensure("planning_areas.geojson", folder).read_text())
