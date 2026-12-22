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
OPENINGS_PATH = Path(__file__).parent / "data" / "station_openings.csv"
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


# Real stations are listed with their codes, e.g. "KHATIB MRT STATION (NS14)".
# Names without one are mostly shops inside stations.
STATION_NAME = re.compile(r"(.+ (?:MRT|LRT) STATION) \((.+)\)")
# OneMap lists Jurong East only under its future Jurong Region Line code
CODE_ALIASES = {"JE5": "NS1"}


def fetch_mrt_stations(path: Path = MRT_PATH) -> pd.DataFrame:
    """Return every MRT/LRT station that has an opening date, with coordinates.

    Columns: station, codes, lat, lon, opened. Interchanges have one row per
    line, because each line has its own platforms and opening date.
    """
    stations = pd.read_csv(path) if path.exists() else _download_stations(path)
    return add_opening_dates(stations)


def add_opening_dates(stations: pd.DataFrame, openings_path: Path = OPENINGS_PATH) -> pd.DataFrame:
    """Join opening dates by station code and drop stations without one (not open yet).

    To add a newly opened station, add a row to station_openings.csv.
    """
    opened = pd.read_csv(openings_path, parse_dates=["opened"]).set_index("code")["opened"]

    def first_opening(codes: str):
        dates = [opened[c] for c in (CODE_ALIASES.get(c, c) for c in codes.split(" / ")) if c in opened.index]
        return min(dates) if dates else pd.NaT

    out = stations.assign(opened=pd.to_datetime(stations["codes"].map(first_opening)))
    skipped = out[out["opened"].isna()]
    if len(skipped):
        print(f"No opening date, treated as not open: {', '.join(sorted(skipped['codes']))}")
    return out.dropna(subset=["opened"]).reset_index(drop=True)


def _download_stations(path: Path) -> pd.DataFrame:
    """Page through OneMap search results for stations and save them to path."""

    def get_page(args):
        data = _search(*args)
        time.sleep(REQUEST_DELAY_S)
        return data["results"]

    stations = {}
    with ThreadPoolExecutor(WORKERS) as pool:
        # OneMap leaves Bayfront out of the general search, so ask for it by name
        for query in ("MRT STATION", "LRT STATION", "BAYFRONT MRT STATION"):
            first = _search(query)
            pages = [(query, p) for p in range(2, int(first.get("totalNumPages", 1)) + 1)]
            for results in [first["results"], *pool.map(get_page, pages)]:
                for r in results:
                    match = STATION_NAME.fullmatch(r["SEARCHVAL"].strip())
                    if match:
                        stations[match.groups()] = (float(r["LATITUDE"]), float(r["LONGITUDE"]))
    if not stations:  # never cache an empty file, later runs would reuse it
        raise OneMapError("OneMap returned no MRT/LRT stations")
    out = pd.DataFrame([(*k, *v) for k, v in sorted(stations.items())], columns=["station", "codes", "lat", "lon"])
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    print(f"Saved {len(out)} station entries to {path}")
    return out
