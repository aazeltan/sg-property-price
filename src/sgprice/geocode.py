"""Geocode HDB addresses and MRT stations with Singapore's OneMap API.

OneMap's search endpoint is free and needs no token. Results are cached to
CSV so each address is only looked up once (~10k unique blocks in total).
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

SEARCH_URL = "https://www.onemap.gov.sg/api/common/elastic/search"
ADDRESS_CACHE = Path("data/raw/geocode_cache.csv")
MRT_PATH = Path("data/raw/mrt_stations.csv")
REQUEST_DELAY_S = 0.3  # stay well under OneMap's rate limit


def _search(query: str, page: int = 1) -> dict:
    params = {"searchVal": query, "returnGeom": "Y", "getAddrDetails": "Y", "pageNum": page}
    for attempt in range(3):
        try:
            resp = requests.get(SEARCH_URL, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException:
            time.sleep(2 ** attempt)
    return {"found": 0, "results": []}


def geocode_address(block: str, street: str) -> tuple[float | None, float | None, str | None]:
    """Return (lat, lon, postal code) for an HDB block, or Nones if not found."""
    data = _search(f"{block} {street}")
    if not data.get("results"):
        return None, None, None
    top = data["results"][0]
    return float(top["LATITUDE"]), float(top["LONGITUDE"]), top.get("POSTAL")


def geocode_addresses(df: pd.DataFrame, cache_path: Path = ADDRESS_CACHE) -> pd.DataFrame:
    """Return a table of block, street_name, lat, lon, postal for all unique addresses."""
    cache = pd.read_csv(cache_path, dtype={"postal": str}) if cache_path.exists() else pd.DataFrame(
        columns=["block", "street_name", "lat", "lon", "postal"]
    )
    done = set(zip(cache["block"].astype(str), cache["street_name"]))
    todo = df[["block", "street_name"]].astype(str).drop_duplicates()
    todo = [(b, s) for b, s in todo.itertuples(index=False) if (b, s) not in done]
    print(f"{len(done)} addresses cached, {len(todo)} to look up")

    rows = []
    for i, (block, street) in enumerate(todo, 1):
        lat, lon, postal = geocode_address(block, street)
        rows.append({"block": block, "street_name": street, "lat": lat, "lon": lon, "postal": postal})
        time.sleep(REQUEST_DELAY_S)
        if i % 200 == 0 or i == len(todo):  # save progress so a crash doesn't lose work
            cache = pd.concat([cache, pd.DataFrame(rows)], ignore_index=True)
            cache.to_csv(cache_path, index=False)
            rows = []
            print(f"  geocoded {i}/{len(todo)}")
    return cache


def fetch_mrt_stations(path: Path = MRT_PATH) -> pd.DataFrame:
    """Collect MRT/LRT station coordinates by paging through OneMap search results."""
    if path.exists():
        return pd.read_csv(path)
    stations = {}
    for query in ("MRT STATION", "LRT STATION"):
        first = _search(query)
        for page in range(1, int(first.get("totalNumPages", 1)) + 1):
            data = first if page == 1 else _search(query, page)
            for r in data.get("results", []):
                name = r["SEARCHVAL"]
                if name.endswith(("MRT STATION", "LRT STATION")) and name not in stations:
                    stations[name] = (float(r["LATITUDE"]), float(r["LONGITUDE"]))
            time.sleep(REQUEST_DELAY_S)
    out = pd.DataFrame([{"station": k, "lat": v[0], "lon": v[1]} for k, v in stations.items()])
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"Saved {len(out)} stations to {path}")
    return out
