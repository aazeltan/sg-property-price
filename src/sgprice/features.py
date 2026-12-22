"""Feature engineering for HDB resale transactions.

Note: price_psf is computed for analysis and charts only. Never use it as a
model input when predicting resale_price, because price = psf x floor area
(that would leak the answer into the features).
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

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


def add_location_features(df: pd.DataFrame, coords: pd.DataFrame, mrt: pd.DataFrame) -> pd.DataFrame:
    """Join lat/lon and add distance to CBD and to the nearest MRT/LRT station."""
    # Work out distances once per address, then join. ~10k addresses x ~200
    # stations is tiny; ~1M sales x ~200 stations would need several GB.
    loc = coords.copy()
    loc["block"] = loc["block"].astype(str)
    loc["lat"] = loc["lat"].astype(float)
    loc["lon"] = loc["lon"].astype(float)
    loc["dist_cbd_km"] = haversine_km(loc["lat"], loc["lon"], CBD_LAT, CBD_LON)
    loc["dist_mrt_km"] = np.nan
    loc["nearest_mrt"] = None

    has_coords = loc["lat"].notna() & loc["lon"].notna()
    if has_coords.any():
        lat = loc.loc[has_coords, "lat"].to_numpy()[:, None]
        lon = loc.loc[has_coords, "lon"].to_numpy()[:, None]
        d = haversine_km(lat, lon, mrt["lat"].to_numpy()[None, :], mrt["lon"].to_numpy()[None, :])
        idx = d.argmin(axis=1)
        loc.loc[has_coords, "dist_mrt_km"] = d[np.arange(len(idx)), idx]
        loc.loc[has_coords, "nearest_mrt"] = mrt["station"].to_numpy()[idx]

    # many_to_one: fail loudly if an address appears twice, which would duplicate sales
    return df.merge(loc, on=["block", "street_name"], how="left", validate="many_to_one")
