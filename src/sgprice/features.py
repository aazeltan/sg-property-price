"""Feature engineering for HDB resale transactions.

Note: price_psf is computed for analysis and charts only. Never use it as a
model input when predicting resale_price, because price = psf x floor area
(that would leak the answer into the features).
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from sgprice.geocode import normalise_road

# Raffles Place MRT, a common proxy for the CBD
CBD_LAT, CBD_LON = 1.2840, 103.8515
HDB_LEASE_YEARS = 99
EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km. Works on scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


def parse_remaining_lease(value) -> float:
    """'61 years 04 months' -> 61.33. Plain numbers are treated as years."""
    if pd.isna(value):
        return np.nan
    if isinstance(value, (int, float)):
        return float(value)
    years = re.search(r"(\d+)\s*year", str(value))
    months = re.search(r"(\d+)\s*month", str(value))
    if not years and not months:
        try:
            return float(value)
        except ValueError:
            return np.nan
    return (int(years.group(1)) if years else 0) + (int(months.group(1)) if months else 0) / 12


def storey_mid(storey_range: str) -> float:
    """'10 TO 12' -> 11.0"""
    nums = [int(n) for n in re.findall(r"\d+", str(storey_range))]
    return float(np.mean(nums)) if nums else np.nan


def add_basic_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["block"] = out["block"].astype(str)
    out["month"] = pd.to_datetime(out["month"])
    out["year"] = out["month"].dt.year
    # months since Jan 1990, useful as a simple time trend
    out["t_months"] = (out["year"] - 1990) * 12 + out["month"].dt.month - 1

    out["storey_mid"] = out["storey_range"].map(storey_mid)
    out["flat_age"] = out["year"] - out["lease_commence_date"]
    if "remaining_lease" in out:
        out["remaining_lease_yrs"] = out["remaining_lease"].map(parse_remaining_lease)
    else:
        out["remaining_lease_yrs"] = np.nan
    # fill gaps from lease start date
    fallback = HDB_LEASE_YEARS - out["flat_age"]
    out["remaining_lease_yrs"] = out["remaining_lease_yrs"].fillna(fallback)

    out["remaining_lease_yrs"] = out["remaining_lease_yrs"].clip(upper=HDB_LEASE_YEARS)
    out["flat_type"] = out["flat_type"].str.upper().str.replace("MULTI-GENERATION", "MULTI GENERATION")
    out["flat_model"] = out["flat_model"].str.title()
    out["price_psf"] = out["resale_price"] / (out["floor_area_sqm"] * 10.7639)  # analysis only
    return out


def add_building_features(df: pd.DataFrame, buildings: pd.DataFrame) -> pd.DataFrame:
    """Add the number of floors in the block. Demolished blocks are not in HDB's list, so stay blank."""
    roads = {s: normalise_road(s) for s in df["street_name"].unique()}
    out = df.assign(road=df["street_name"].map(roads))
    return out.merge(buildings[["block", "road", "max_floor"]], on=["block", "road"], how="left", validate="many_to_one").drop(columns="road")


def add_location_features(df: pd.DataFrame, coords: pd.DataFrame, mrt: pd.DataFrame) -> pd.DataFrame:
    """Join lat/lon and add distance to the CBD and to the nearest open MRT/LRT station.

    Only stations already open at the start of the sale month count, so a 1995
    sale never gets a distance to a station that did not exist yet.
    """
    # Work out distances once per address, then look them up per sale. ~10k addresses
    # x ~200 stations is tiny; ~1M sales x ~200 stations would need several GB.
    loc = coords.reset_index(drop=True)
    loc["block"] = loc["block"].astype(str)
    loc["lat"] = loc["lat"].astype(float)
    loc["lon"] = loc["lon"].astype(float)
    loc["dist_cbd_km"] = haversine_km(loc["lat"], loc["lon"], CBD_LAT, CBD_LON)
    loc["_row"] = loc.index
    # many_to_one: fail loudly if an address appears twice, which would duplicate sales
    out = df.merge(loc, on=["block", "street_name"], how="left", validate="many_to_one")

    # With stations in opening order, column k of `nearest` is the closest of the
    # first k+1 stations: the answer for any sale made when k+1 were open.
    mrt = mrt.sort_values("opened", ignore_index=True)
    d = haversine_km(
        loc["lat"].to_numpy()[:, None], loc["lon"].to_numpy()[:, None],
        mrt["lat"].to_numpy()[None, :], mrt["lon"].to_numpy()[None, :],
    )
    best = np.minimum.accumulate(d, axis=1)
    is_new_best = d < np.concatenate([np.full((len(d), 1), np.inf), best[:, :-1]], axis=1)
    nearest = np.maximum.accumulate(np.where(is_new_best, np.arange(d.shape[1]), 0), axis=1)

    n_open = np.searchsorted(mrt["opened"].to_numpy(), out["month"].to_numpy(), side="right")
    ok = (out["lat"].notna() & (n_open > 0)).to_numpy()
    row, k = out.loc[ok, "_row"].astype(int).to_numpy(), n_open[ok] - 1
    out["dist_mrt_km"] = np.nan
    out["nearest_mrt"] = None
    out.loc[ok, "dist_mrt_km"] = best[row, k]
    out.loc[ok, "nearest_mrt"] = mrt["station"].to_numpy()[nearest[row, k]]
    return out.drop(columns="_row")
