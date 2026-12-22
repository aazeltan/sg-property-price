"""Prepare the compact data file behind the price history map."""
from __future__ import annotations

import numpy as np
import pandas as pd

from sgprice.history import ALL_TOWNS, ALL_TYPES, FLAT_TYPES


def simplify(points: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas-Peucker: drop points that move the line by less than `tolerance`."""
    keep = np.zeros(len(points), dtype=bool)
    # A ring starts and ends at the same point, so also pin the farthest one
    far = int(np.argmax(np.hypot(*(points - points[0]).T)))
    keep[[0, far, -1]] = True
    stack = [(0, far), (far, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg, rel = points[b] - points[a], points[a + 1:b] - points[a]
        length = np.hypot(*seg)
        dist = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / length if length else np.hypot(*rel.T)
        i = int(np.argmax(dist))
        if dist[i] > tolerance:
            mid = a + 1 + i
            keep[mid] = True
            stack += [(a, mid), (mid, b)]
    return points[keep]


def land_outlines(geojson: dict, tolerance: float = 0.0005, min_size: float = 0.003) -> list:
    """Simplified outer rings as [[lon, lat], ...]. Tolerance 0.0005 degrees is about 55 m."""
    rings = []
    for feature in geojson["features"]:
        geom = feature["geometry"]
        polygons = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        for polygon in polygons:
            ring = np.array([p[:2] for p in polygon[0]])
            if np.ptp(ring, axis=0).max() < min_size:  # skip tiny islets
                continue
            rings.append(simplify(ring, tolerance).round(4).tolist())
    return rings


def block_points(df: pd.DataFrame, towns: list[str]) -> list:
    """[lon, lat, first lease year, town number] for each block with coordinates."""
    b = df.dropna(subset=["lat", "lon"]).groupby(["block", "street_name"], as_index=False).agg(
        lat=("lat", "first"), lon=("lon", "first"), built=("lease_commence_date", "min"), town=("town", "last")
    )
    number = {t: i for i, t in enumerate(towns)}
    b = b[b["town"].isin(number)]
    return [[round(r.lon, 4), round(r.lat, 4), int(r.built), number[r.town]] for r in b.itertuples()]


def build_map_data(df: pd.DataFrame, history: pd.DataFrame, cpi: pd.Series, geojson: dict) -> dict:
    """Everything the page needs. Missing years are None, so charts show a gap."""
    towns = sorted(set(history["town"]) - {ALL_TOWNS})
    years = list(range(int(df["year"].min()), int(df["year"].max()) + 1))

    def cell(g):
        g = g.set_index("year").reindex(years)
        clean = lambda s, digits: [None if pd.isna(v) else round(float(v), digits) for v in s]  # noqa: E731
        return {"price": clean(g["median_price"], 0), "index": clean(g["index"], 4), "sales": clean(g["sales"], 0)}

    cells = {}
    for (town, flat_type), g in history.groupby(["town", "flat_type"]):
        cells.setdefault(town, {})[flat_type] = cell(g)
    return {
        "years": years,
        "towns": towns,
        "types": [ALL_TYPES, *FLAT_TYPES],
        "lastMonth": df["month"].max().strftime("%B %Y"),
        "sales": len(df),
        "cpi": [round(float(cpi[y]), 2) for y in years],
        "cells": cells,
        "land": land_outlines(geojson),
        "blocks": block_points(df, towns),
    }
