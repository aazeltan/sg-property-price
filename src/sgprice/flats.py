"""Turn a few facts about a flat into everything the model needs.

People know their block, flat type, size and floor. The rest (town, lease, MRT
distance) is the same for the whole block, so we look it up: from past sales of
the block or, if it has none, from the closest block on the same street.
"""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd

from sgprice.features import HDB_LEASE_YEARS
from sgprice.geocode import normalise_road

PLACE = ["town", "lat", "lon", "dist_cbd_km", "dist_mrt_km", "nearest_mrt"]
SIMILAR_AGE = 8  # years
KEYS = ["block", "road", "flat_type"]
LEASE_STEP = 10  # streets and towns can be narrowed to blocks with, say, 70 to 79 years left
ANY_BLOCK, WHOLE_TOWN = " (ANY BLOCK)", " (WHOLE TOWN)"


def is_place(address: str) -> bool:
    """True for a street or town, False for one exact block."""
    return address.strip().upper().endswith((ANY_BLOCK, WHOLE_TOWN))


class UnknownFlat(ValueError):
    """We cannot price this flat; the message says what to change."""


def block_number(block: str) -> int:
    """684 for 684B. Neighbouring blocks have close numbers."""
    digits = re.search(r"\d+", block)
    return int(digits.group()) if digits else 0


def plain_text(table: pd.DataFrame) -> pd.DataFrame:
    """Store text the ordinary way instead of with pyarrow, so a saved model opens without that 166 MB library."""
    plain = pd.StringDtype("python", na_value=np.nan)
    types = {}
    for name, kind in table.dtypes.items():
        if isinstance(kind, pd.StringDtype):
            types[name] = plain
        elif isinstance(kind, pd.CategoricalDtype) and isinstance(kind.categories.dtype, pd.StringDtype):
            types[name] = pd.CategoricalDtype(kind.categories.astype(plain), kind.ordered)
    return table.astype(types).set_axis(pd.Index(list(table.columns), dtype=object), axis=1)


class FlatFinder:
    def __init__(self, sales: pd.DataFrame, buildings: pd.DataFrame):
        """`buildings` lists the blocks standing today (`load_buildings`)."""
        # The latest sale has the current nearest MRT
        s = sales.dropna(subset=["lat"]).sort_values("month", kind="stable")
        s = s.assign(road=s["street_name"].map({x: normalise_road(x) for x in s["street_name"].unique()}))
        groups = s.groupby(KEYS)
        known = groups[[*PLACE, "lease_commence_date"]].last()
        known["flat_model"] = groups["flat_model"].agg(lambda m: m.mode()[0])
        area = groups["floor_area_sqm"]
        known["median_area"], known["min_area"], known["max_area"] = area.median(), area.min(), area.max()

        self.buildings = plain_text(buildings).set_index(["block", "road"]).sort_index()
        self.known = known[known.index.droplevel("flat_type").isin(self.buildings.index)].reset_index()
        self.known = plain_text(self.known)
        self.by_road = dict(list(self.known.groupby("road")))
        self.now = s["month"].max()

    def addresses(self) -> list[str]:
        """Every block we can price, as '684B CHOA CHU KANG CRESCENT', in street order."""
        sold = {road: set(rows["flat_type"]) for road, rows in self.by_road.items()}
        blocks = set(zip(self.known["block"], self.known["road"]))
        usable = [
            (road, block_number(block), block) for (block, road), types in self.buildings["flat_types"].items()
            if (block, road) in blocks or sold.get(road, set()).intersection(types)
        ]
        return [f"{block} {road}" for road, _, block in sorted(usable)]

    def places(self) -> list[str]:
        """Towns, then streets, for people who do not know the exact block."""
        return [t + WHOLE_TOWN for t in sorted(self.known["town"].unique())] + [r + ANY_BLOCK for r in sorted(self.by_road)]

    def _in_place(self, place: str) -> pd.DataFrame:
        """Every block and flat type sold in a street or town, with its number of floors."""
        name = place.strip().upper()
        if name.endswith(WHOLE_TOWN):
            rows = self.known[self.known["town"] == name.removesuffix(WHOLE_TOWN)]
        else:
            rows = self.known[self.known["road"] == normalise_road(name.removesuffix(ANY_BLOCK))]
        if rows.empty:
            raise UnknownFlat(f"There are no past sales in {place}")
        rows = rows.join(self.buildings["max_floor"], on=["block", "road"])
        return rows.assign(lease_from=(self._lease_left(rows) // LEASE_STEP * LEASE_STEP).astype(int))

    def _lease_left(self, flats: pd.DataFrame) -> pd.Series:
        years_used = self.now.year + (self.now.month - 1) / 12 - flats["lease_commence_date"]
        return (HDB_LEASE_YEARS - years_used).clip(upper=HDB_LEASE_YEARS)

    def blocks_in(self, place: str, lease_from: int | None = None) -> set[str]:
        rows = self._in_place(place)
        rows = rows if lease_from is None else rows[rows["lease_from"] == lease_from]
        return set(rows["block"] + " " + rows["road"])

    def _place_options(self, place: str) -> dict:
        rows = self._in_place(place)

        def sizes(same: pd.DataFrame) -> dict:
            return {"median_area": float(same["median_area"].median()), "min_area": float(same["min_area"].min()),
                    "max_area": float(same["max_area"].max()), "max_floor": int(same["max_floor"].max())}

        # `leases`: the same facts for each lease group, by its lowest number of years left
        found = {t: sizes(g) | {"leases": {int(years): sizes(same) for years, same in g.groupby("lease_from")}}
                 for t, g in rows.groupby("flat_type")}
        return {"max_floor": int(rows["max_floor"].max()), "middle_floor": max(1, int(rows["max_floor"].median()) // 2),
                "flat_types": found}

    def find_all(self, place: str, flat_type: str, floor: int, area: float | None = None, lease_from: int | None = None) -> pd.DataFrame:
        """The same flat in every block of a street or town that has this type and floor.

        `lease_from` keeps only blocks with that many years of lease left, or up to 9 more.
        """
        flat_type = flat_type.strip().upper()
        rows = self._in_place(place)
        rows = rows[rows["flat_type"] == flat_type]
        if rows.empty:
            raise UnknownFlat(f"There are no past {flat_type} sales in {place}")
        if lease_from is not None:
            rows = rows[rows["lease_from"] == lease_from]
            if rows.empty:
                raise UnknownFlat(f"No {flat_type} block in {place} has {lease_from} to {lease_from + LEASE_STEP - 1} years of lease left")
        if area is not None and area <= 0:
            raise UnknownFlat("Area must be above 0")
        tall = rows[rows["max_floor"] >= floor]
        if floor < 1 or tall.empty:
            raise UnknownFlat(f"Floor must be between 1 and {rows['max_floor'].max():.0f} for {flat_type} flats in {place}")
        return self._complete(tall.assign(floor_area_sqm=float(area or rows["median_area"].median()), borrowed_from=None), floor)

    def _complete(self, flats: pd.DataFrame, floor: int) -> pd.DataFrame:
        return flats.assign(
            # HDB publishes floors in bands of 3 (10 TO 12), so use the middle of the band
            storey_mid=math.ceil(floor / 3) * 3 - 1.0,
            remaining_lease_yrs=self._lease_left(flats),
        ).reset_index(drop=True)

    def options(self, address: str) -> dict:
        """What this block, street or town offers: floors, and each flat type with its median size."""
        if is_place(address):
            return self._place_options(address)
        block, road = self._parse(address)
        rows = self.by_road.get(road, self.known.iloc[:0])
        types = sorted({*self.buildings.at[(block, road), "flat_types"], *rows.loc[rows["block"] == block, "flat_type"]})
        found = {}
        for flat_type in types:
            try:
                facts = self._facts(block, road, flat_type)
            except UnknownFlat:
                continue
            found[flat_type] = {k: float(facts[k]) for k in ("median_area", "min_area", "max_area")}
        if not found:
            raise UnknownFlat(f"There are no past sales near {block} {road} to compare with yet")
        top = int(self.buildings.at[(block, road), "max_floor"])
        return {"max_floor": top, "middle_floor": max(1, top // 2), "flat_types": found}

    def every_flat(self) -> pd.DataFrame:
        """One row for each flat type in each block we can price, in the order of `addresses`."""
        rows = []
        for address in self.addresses():
            block, road = self._parse(address)
            for flat_type in self.options(address)["flat_types"]:
                rows.append(self._facts(block, road, flat_type) | {
                    "block": block, "road": road, "flat_type": flat_type, "max_floor": self.buildings.at[(block, road), "max_floor"]})
        flats = pd.DataFrame(rows)
        borrowed = flats["borrowed_from"].astype(object)  # pandas would turn None into NaN, which counts as true
        return flats.assign(borrowed_from=borrowed.where(borrowed.notna(), None).astype(object))

    def find(self, address: str, flat_type: str, floor: int, area: float | None = None) -> pd.DataFrame:
        """One-row table ready for PriceModel. Without an area, uses the median size.

        `borrowed_from` names the neighbouring block used when this one has no past sale.
        """
        block, road = self._parse(address)
        flat_type = flat_type.strip().upper()
        facts = self._facts(block, road, flat_type)
        max_floor = self.buildings.at[(block, road), "max_floor"]
        if not 1 <= floor <= max_floor:
            raise UnknownFlat(f"Floor must be between 1 and {max_floor:.0f} for {block} {road}")
        if area is not None and area <= 0:
            raise UnknownFlat("Area must be above 0")
        return self._complete(pd.DataFrame([facts | {
            "block": block, "road": road, "flat_type": flat_type, "max_floor": max_floor,
            "floor_area_sqm": float(area or facts["median_area"]),
        }]), floor)

    def _parse(self, address: str) -> tuple[str, str]:
        block, _, street = address.strip().upper().partition(" ")
        road = normalise_road(street)
        if (block, road) not in self.buildings.index:
            raise UnknownFlat(f"{block} {road} is not in HDB's list of current blocks".replace("  ", " "))
        return block, road

    def _facts(self, block: str, road: str, flat_type: str) -> dict:
        rows = self.by_road.get(road, self.known.iloc[:0])
        same_type = rows[rows["flat_type"] == flat_type]
        exact = same_type[same_type["block"] == block]
        if len(exact):
            return exact.iloc[0].to_dict() | {"borrowed_from": None}

        built = self.buildings.loc[(block, road)]
        if flat_type not in built["flat_types"]:
            here = sorted({*built["flat_types"], *rows.loc[rows["block"] == block, "flat_type"]})
            raise UnknownFlat(f"{block} {road} has no {flat_type} flats, only: {', '.join(here) or 'rental flats'}")
        if same_type.empty:
            raise UnknownFlat(f"There are no past {flat_type} sales on {road} to compare with yet")
        lease_start = int(built["year_built"]) + 1  # leases usually start the year after completion
        # Similar age matters as much as distance: new blocks have newer flat models
        gap = (same_type["block"].map(block_number) - block_number(block)).abs()
        age_gap = (same_type["lease_commence_date"] - lease_start).abs()
        facts = same_type.loc[(np.minimum(gap, 100) + 5 * age_gap).idxmin()].to_dict()
        facts |= {"borrowed_from": f"{facts['block']} {road}", "lease_commence_date": lease_start}
        if age_gap.min() > SIMILAR_AGE:
            # Only much older or newer blocks here. Sizes and models follow the year built more
            # than the street, so take those from flats of the same age, in this town if possible.
            peers = self.known[self.known["flat_type"] == flat_type]
            peers = peers[(peers["lease_commence_date"] - lease_start).abs() <= SIMILAR_AGE]
            in_town = peers[peers["town"] == facts["town"]]
            peers = in_town if len(in_town) else peers
            if len(peers):
                facts |= {"flat_model": peers["flat_model"].mode()[0], "median_area": peers["median_area"].median(),
                          "min_area": peers["min_area"].min(), "max_area": peers["max_area"].max()}
        own = rows[rows["block"] == block]  # another flat type in this very block gives the exact place and lease
        if len(own):
            facts |= own.iloc[0][[*PLACE, "lease_commence_date"]].to_dict()
        return facts
