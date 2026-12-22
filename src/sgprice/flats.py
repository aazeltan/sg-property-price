"""Turn a few facts about a flat into everything the model needs.

People know their block, flat type, size and floor. The rest (town, lease, MRT
distance) is the same for the whole block, so we look it up from past sales.
"""
from __future__ import annotations

import math

import pandas as pd

from sgprice.features import HDB_LEASE_YEARS
from sgprice.geocode import normalise_road

BLOCK_FACTS = ["town", "lat", "lon", "dist_cbd_km", "dist_mrt_km", "nearest_mrt", "lease_commence_date", "max_floor"]


class UnknownFlat(ValueError):
    """No past sale matches; the message says what to change."""


class FlatFinder:
    def __init__(self, sales: pd.DataFrame):
        # The latest sale has the current nearest MRT
        s = sales.dropna(subset=["lat"]).sort_values("month", kind="stable")
        s = s.assign(road=s["street_name"].map({x: normalise_road(x) for x in s["street_name"].unique()}))
        keys = ["block", "road", "flat_type"]
        self.known = s.groupby(keys)[BLOCK_FACTS].last()
        self.known["flat_model"] = s.groupby(keys)["flat_model"].agg(lambda m: m.mode()[0])
        self.known["typical_area"] = s.groupby(keys)["floor_area_sqm"].median()
        self.now = s["month"].max()

    def find(self, block: str, street: str, flat_type: str, floor: int, area: float | None = None) -> pd.DataFrame:
        """One-row table ready for PriceModel. Without an area, uses the block's typical size."""
        block, road, flat_type = str(block).strip().upper(), normalise_road(street), flat_type.strip().upper()
        if floor < 1:
            raise UnknownFlat("Floor must be 1 or higher")
        if area is not None and area <= 0:
            raise UnknownFlat("Area must be above 0")
        try:
            facts = self.known.loc[(block, road, flat_type)]
        except KeyError:
            types = self.known.index[
                (self.known.index.get_level_values("block") == block) & (self.known.index.get_level_values("road") == road)
            ].get_level_values("flat_type")
            if len(types):
                raise UnknownFlat(f"{block} {road} has no past {flat_type} sales, only: {', '.join(types)}") from None
            raise UnknownFlat(f"No past sales found for {block} {road}") from None
        if floor > facts["max_floor"]:
            raise UnknownFlat(f"{block} {road} only has {facts['max_floor']:.0f} floors")
        flat = facts.to_dict() | {
            "block": block, "street_name": road, "flat_type": flat_type,
            "floor_area_sqm": float(area or facts["typical_area"]),
            # HDB publishes floors in bands of 3 (10 TO 12), so use the middle of the band
            "storey_mid": math.ceil(floor / 3) * 3 - 1.0,
            "remaining_lease_yrs": min(
                HDB_LEASE_YEARS, facts["lease_commence_date"] + HDB_LEASE_YEARS - (self.now.year + (self.now.month - 1) / 12)
            ),
        }
        return pd.DataFrame([flat])
