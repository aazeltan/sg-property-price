"""Geocode HDB addresses and MRT stations with Singapore's OneMap API.

OneMap is free but needs an access token from a registered account. Set it in
the ONEMAP_TOKEN environment variable (never commit it). Results are cached to
CSV so each address is only looked up once (~10k unique blocks in total).
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd
import requests

SEARCH_URL = "https://www.onemap.gov.sg/api/common/elastic/search"
ADDRESS_CACHE = Path("data/raw/geocode_cache.csv")
MRT_PATH = Path("data/raw/mrt_stations.csv")
REQUEST_DELAY_S = 0.3  # stay well under OneMap's rate limit
MAX_CONSECUTIVE_FAILURES = 5  # stop early if OneMap is down or blocking us


class OneMapError(RuntimeError):
    """OneMap could not be reached. Different from "reached, but no match"."""


class OneMapAuthError(OneMapError):
    """The access token is missing, wrong or expired."""


def _search(query: str, page: int = 1) -> dict:
    """Query OneMap, retrying with backoff. Raises OneMapError if every attempt fails."""
    params = {"searchVal": query, "returnGeom": "Y", "getAddrDetails": "Y", "pageNum": page}
    token = os.environ.get("ONEMAP_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    error = None
    for attempt in range(3):
        if attempt:
            time.sleep(2 ** attempt)
        try:
            resp = requests.get(SEARCH_URL, params=params, headers=headers, timeout=30)
            if resp.status_code in (401, 403):  # retrying cannot fix a bad token
                raise OneMapAuthError("OneMap rejected the request; set ONEMAP_TOKEN to a current token")
            resp.raise_for_status()
            data = resp.json()
            if "results" in data:
                return data
            error = f"unexpected response: {data}"
        except requests.RequestException as exc:
            error = exc
    raise OneMapError(f"OneMap search for {query!r} failed: {error}")


def geocode_address(block: str, street: str) -> tuple[float | None, float | None, str | None]:
    """Return (lat, lon, postal code) for an HDB block, or Nones if not found."""
    data = _search(f"{block} {street}")
    if not data["results"]:
        return None, None, None
    top = data["results"][0]
    return float(top["LATITUDE"]), float(top["LONGITUDE"]), top.get("POSTAL")


def geocode_addresses(df: pd.DataFrame, cache_path: Path = ADDRESS_CACHE) -> pd.DataFrame:
    """Return a table of block, street_name, lat, lon, postal for all unique addresses.

    Addresses OneMap does not know are cached with empty coordinates. Addresses
    whose request failed are not cached, so the next run tries them again.
    """
    cache = pd.read_csv(cache_path, dtype={"postal": str}) if cache_path.exists() else pd.DataFrame(
        columns=["block", "street_name", "lat", "lon", "postal"]
    )
    done = set(zip(cache["block"].astype(str), cache["street_name"]))
    todo = df[["block", "street_name"]].astype(str).drop_duplicates()
    todo = [(b, s) for b, s in todo.itertuples(index=False) if (b, s) not in done]
    print(f"{len(done)} addresses cached, {len(todo)} to look up")

    rows, failed, streak = [], 0, 0
    for i, (block, street) in enumerate(todo, 1):
        error = None
        try:
            lat, lon, postal = geocode_address(block, street)
            rows.append({"block": block, "street_name": street, "lat": lat, "lon": lon, "postal": postal})
            streak = 0
        except OneMapError as exc:
            error = exc
            failed += 1
            streak += 1
        give_up = streak >= MAX_CONSECUTIVE_FAILURES or isinstance(error, OneMapAuthError)
        # save progress so a crash doesn't lose work
        if rows and (i % 200 == 0 or i == len(todo) or give_up):
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache = pd.concat([cache, pd.DataFrame(rows)], ignore_index=True)
            cache.to_csv(cache_path, index=False)
            rows = []
            print(f"  geocoded {i}/{len(todo)}")
        if give_up:
            raise OneMapError(f"Stopped at {i}/{len(todo)}, progress saved; rerun to resume. {error}") from error
        time.sleep(REQUEST_DELAY_S)
    if failed:
        print(f"  WARNING: {failed} lookups failed and were not cached; rerun to retry them")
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
            for r in data["results"]:
                name = r["SEARCHVAL"]
                if name.endswith(("MRT STATION", "LRT STATION")) and name not in stations:
                    stations[name] = (float(r["LATITUDE"]), float(r["LONGITUDE"]))
            time.sleep(REQUEST_DELAY_S)
    if not stations:  # never cache an empty file, later runs would reuse it
        raise OneMapError("OneMap returned no MRT/LRT stations")
    out = pd.DataFrame([{"station": k, "lat": v[0], "lon": v[1]} for k, v in stations.items()])
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"Saved {len(out)} stations to {path}")
    return out
