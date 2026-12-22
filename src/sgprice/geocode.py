"""Geocode HDB addresses and MRT stations with Singapore's OneMap API.

OneMap is free but needs an access token from a registered account. Set it in
the ONEMAP_TOKEN environment variable (never commit it). Results are cached to
CSV so each address is only looked up once (~10k unique blocks in total).
"""
from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

SEARCH_URL = "https://www.onemap.gov.sg/api/common/elastic/search"
ADDRESS_CACHE = Path("data/raw/geocode_cache.csv")
MRT_PATH = Path("data/raw/mrt_stations.csv")
# Each request takes ~1s, so 4 workers pausing 0.3s make ~180 requests a minute
WORKERS = 4
REQUEST_DELAY_S = 0.3
BATCH_SIZE = 20  # progress is saved after every batch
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


# HDB's street abbreviations -> the full words OneMap uses
ABBREVIATIONS = {
    "AVE": "AVENUE", "BT": "BUKIT", "C'WEALTH": "COMMONWEALTH", "CL": "CLOSE", "CRES": "CRESCENT",
    "CTR": "CENTRE", "CTRL": "CENTRAL", "DR": "DRIVE", "GDNS": "GARDENS", "HTS": "HEIGHTS",
    "JLN": "JALAN", "KG": "KAMPONG", "LOR": "LORONG", "MKT": "MARKET", "NTH": "NORTH", "PK": "PARK",
    "PL": "PLACE", "RD": "ROAD", "ST": "STREET", "ST.": "SAINT", "STH": "SOUTH", "TER": "TERRACE",
    "TG": "TANJONG", "UPP": "UPPER",
}


def normalise_road(name: str) -> str:
    """'C'WEALTH AVE' and 'Commonwealth Avenue' -> 'COMMONWEALTH AVENUE'"""
    words = [ABBREVIATIONS.get(w, w) for w in str(name).upper().split()]
    return re.sub(r"[^A-Z0-9 ]", "", " ".join(words))


def _pick_match(results: list[dict], block: str, street: str) -> dict | None:
    """Return the result that is really this address, or None.

    OneMap answers with its closest text match. For a demolished block that can
    be another road entirely (15 HOLLAND DR -> 15 HOLLAND GROVE DRIVE), so the
    road must match. If the exact block is gone, a rebuilt block on the same
    site (308 -> 308B) is close enough.
    """
    road = normalise_road(street)
    same_road = [r for r in results if normalise_road(r.get("ROAD_NAME", "")) == road]
    for r in same_road:
        if r.get("BLK_NO") == block:
            return r
    for r in same_road:
        if re.fullmatch(re.escape(block) + "[A-Z]", r.get("BLK_NO", "")):
            return r
    return None


def geocode_address(block: str, street: str) -> tuple[float | None, float | None, str | None]:
    """Return (lat, lon, postal code) for an HDB block, or Nones if not found."""
    match = _pick_match(_search(f"{block} {street}")["results"], block, street)
    if match is None:
        return None, None, None
    return float(match["LATITUDE"]), float(match["LONGITUDE"]), match.get("POSTAL")


def _lookup(address: tuple[str, str]) -> dict | OneMapError:
    """Geocode one address. Returns the error instead of raising, so a batch can finish."""
    block, street = address
    try:
        lat, lon, postal = geocode_address(block, street)
        return {"block": block, "street_name": street, "lat": lat, "lon": lon, "postal": postal}
    except OneMapError as exc:
        return exc
    finally:
        time.sleep(REQUEST_DELAY_S)


def geocode_addresses(df: pd.DataFrame, cache_path: Path = ADDRESS_CACHE) -> pd.DataFrame:
    """Return a table of block, street_name, lat, lon, postal for all unique addresses.

    Addresses OneMap does not know are cached with empty coordinates. Addresses
    whose request failed are not cached, so the next run tries them again.
    """
    cache = pd.read_csv(cache_path, dtype={"block": str, "postal": str}) if cache_path.exists() else pd.DataFrame(
        columns=["block", "street_name", "lat", "lon", "postal"]
    )
    rows = cache.to_dict("records")
    done = set(zip(cache["block"], cache["street_name"]))
    todo = df[["block", "street_name"]].astype(str).drop_duplicates()
    todo = [a for a in todo.itertuples(index=False, name=None) if a not in done]
    print(f"{len(done)} addresses cached, {len(todo)} to look up")

    failed, streak = 0, 0
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(WORKERS) as pool:
        for start in range(0, len(todo), BATCH_SIZE):
            batch = list(pool.map(_lookup, todo[start:start + BATCH_SIZE]))
            error = None
            for result in batch:
                if isinstance(result, OneMapError):
                    error, failed, streak = result, failed + 1, streak + 1
                else:
                    rows.append(result)
                    streak = 0
            cache = pd.DataFrame(rows, columns=cache.columns)
            cache.to_csv(cache_path, index=False)  # so a crash doesn't lose work
            n = start + len(batch)
            if isinstance(error, OneMapAuthError) or streak >= MAX_CONSECUTIVE_FAILURES:
                raise OneMapError(f"Stopped at {n}/{len(todo)}, progress saved; rerun to resume. {error}") from error
            if n % 200 == 0 or n == len(todo):
                print(f"  geocoded {n}/{len(todo)}", flush=True)
    if failed:
        print(f"  WARNING: {failed} lookups failed and were not cached; rerun to retry them")
    return cache


# Real stations are listed with their code, e.g. "KHATIB MRT STATION (NS14)".
# Names without one are mostly shops inside stations.
STATION_NAME = re.compile(r"(.+ (?:MRT|LRT) STATION) \((.+)\)")
# OneMap also lists stations that are not open yet. Checked 22 Dec 2026; update when they
# open: the Jurong Region (JS/JE/JW) and Cross Island (CR) lines, plus these single stations.
# TE30, TE31/DT37 and DT36 open on 26 Dec 2026.
UNOPENED = re.compile(r"(J[SEW]|CR)\d+|CC18|TE10|TE21|TE30|TE31|DT36|DT37")
# Open today, but OneMap only lists it under its future Jurong Region code (JE5)
OPEN_DESPITE_CODE = {"JURONG EAST MRT STATION"}


def _open_station(search_name: str) -> str | None:
    """'KHATIB MRT STATION (NS14)' -> 'KHATIB MRT STATION'; None if not an open station."""
    match = STATION_NAME.fullmatch(search_name.strip())
    if not match:
        return None
    name, codes = match.group(1), match.group(2).split(" / ")
    if name not in OPEN_DESPITE_CODE and all(UNOPENED.fullmatch(c) for c in codes):
        return None
    return name


def fetch_mrt_stations(path: Path = MRT_PATH) -> pd.DataFrame:
    """Collect open MRT/LRT stations by paging through OneMap search results.

    Interchanges have one row per line, because their platforms can be far apart.
    """
    if path.exists():
        return pd.read_csv(path)

    def get_page(args):
        data = _search(*args)
        time.sleep(REQUEST_DELAY_S)
        return data["results"]

    stations = set()
    with ThreadPoolExecutor(WORKERS) as pool:
        for query in ("MRT STATION", "LRT STATION"):
            first = _search(query)
            pages = [(query, p) for p in range(2, int(first.get("totalNumPages", 1)) + 1)]
            for results in [first["results"], *pool.map(get_page, pages)]:
                for r in results:
                    name = _open_station(r["SEARCHVAL"])
                    if name:
                        stations.add((name, float(r["LATITUDE"]), float(r["LONGITUDE"])))
    if not stations:  # never cache an empty file, later runs would reuse it
        raise OneMapError("OneMap returned no MRT/LRT stations")
    out = pd.DataFrame(sorted(stations), columns=["station", "lat", "lon"])
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"Saved {out['station'].nunique()} stations to {path}")
    return out
