"""Data for the instant website: every price worked out in advance, so no server is needed.

A price depends on the block, flat type, floor band and size. The first three have few enough values
to store them all. Sizes are stored at the smallest, median and largest flat sold in the block, and
the page fills in between them (0.04% from the live model on average, on 3,000 sales in 2026).

The page (`site/`) repeats a few sums in JavaScript. tests/test_site.py checks them against Python.
"""
from __future__ import annotations

import json
import math
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from sgprice import profit
from sgprice.flats import ANY_BLOCK, WHOLE_TOWN
from sgprice.geocode import ABBREVIATIONS
from sgprice.model import REASONS
from sgprice.outlook import HORIZONS, Z80
from sgprice.scenarios import SCENARIOS, YEARS, load_real_index, what_if
from sgprice.service import PriceService, range_across, track_record

BAND = 3  # HDB publishes floors in bands of 3
CHUNK = 5_000  # rows explained at a time, to show progress
UNIT = 100  # prices are stored in hundreds of dollars: the page shows thousands


REASON_NAMES = ["average flat", *REASONS]


def slug(town: str) -> str:
    return re.sub(r"[^a-z]+", "-", town.lower()).strip("-")


def _bands(flats: pd.DataFrame, service: PriceService, starts: list[int] | None = None) -> pd.DataFrame:
    """One row per flat and floor band, with the model's inputs filled in. `row` is the flat's index.

    `starts` lists the first floor of each band, by default 1, 4, 7 and so on.
    """
    out = []
    for band, floor in enumerate(starts or range(1, int(flats["max_floor"].max()) + 1, BAND)):
        tall = flats[flats["max_floor"] >= floor]
        out.append(service.finder._complete(tall.assign(row=tall.index), floor).assign(band=band))
    return pd.concat(out, ignore_index=True)


def _sizes(*areas: float) -> list[float]:
    return sorted({round(float(a), 1) for a in areas})


def _hundreds(values) -> list[int]:
    return [int(v) for v in np.rint(np.asarray(values, dtype=float) / UNIT)]


def _reasons(service: PriceService, flats: pd.DataFrame, say=print) -> np.ndarray:
    """Dollar reasons at the median size, starting with the average flat. The slow part."""
    out = []
    for start in range(0, len(flats), CHUNK):
        out.append(service.model.explain(flats.iloc[start:start + CHUNK]).to_numpy())
        say(f"  reasons {min(start + CHUNK, len(flats)):,} of {len(flats):,}")
    return np.concatenate(out)


def _ageing(service: PriceService, lease) -> np.ndarray:
    """Log growth lost to ageing, one column per horizon."""
    return np.column_stack([-service.outlook.growth(pd.Series(np.asarray(lease, dtype=float)), h)["ageing"] for h in HORIZONS]).round(5)


def _at_sizes(service: PriceService, bands: pd.DataFrame, sizes: pd.Series) -> pd.DataFrame:
    """Price and range of each row at each of its sizes. `sizes` holds a list per row."""
    many = bands.assign(floor_area_sqm=sizes).explode("floor_area_sqm")
    many["floor_area_sqm"] = many["floor_area_sqm"].astype(float)
    many["at"] = many.index
    many = many.reset_index(drop=True)
    return pd.concat([many[["at", "floor_area_sqm"]], service.model.predict(many)], axis=1)


def blocks(service: PriceService, flats: pd.DataFrame, say=print) -> list[dict]:
    """The stored record of each row in `flats` (from FlatFinder.every_flat)."""
    flats = flats.reset_index(drop=True)
    b = _bands(flats, service)
    b["floor_area_sqm"] = b["median_area"]
    sizes = [_sizes(*v) for v in flats[["min_area", "median_area", "max_area"]].to_numpy()]
    prices = _at_sizes(service, b, b["row"].map(dict(enumerate(sizes)))).groupby("at")
    prices = [g[["price", "low", "high"]].to_numpy().T for _, g in prices]
    reasons = _reasons(service, b, say)
    lease = b.groupby("row")["remaining_lease_yrs"].first()
    ageing = _ageing(service, lease)
    sold = set(service.sales[["address", "flat_type"]].drop_duplicates().astype(str).itertuples(index=False, name=None))
    records = []
    for i, f in flats.iterrows():
        full = f.copy()
        full["remaining_lease_yrs"], full["floor_area_sqm"] = lease[i], f["median_area"]
        has_sales = (f"{f['block']} {f['road']}", f["flat_type"]) in sold
        records.append({
            "sizes": sizes[i], "usual": float(f["median_area"]), "floors": int(f["max_floor"]), "lease": round(float(lease[i]), 2),
            "ageing": ageing[i].tolist(), "mrt": service.mrt_name(f["nearest_mrt"]), "km": round(float(f["dist_mrt_km"]), 2),
            "notes": service._warnings(full, has_sales), "bands": [],
        })
    for row, p, r in zip(b["row"], prices, reasons):
        records[row]["bands"].append({"price": _hundreds(p[0]), "low": _hundreds(p[1]), "high": _hundreds(p[2]), "why": _hundreds(r)})
    return records


def places(service: PriceService, names: list[str], say=print) -> list[tuple[str, str, dict]]:
    """(place, flat type, record) for streets and towns: the median block, with a range over all of them."""
    out, middle_flats, stored_bands = [], [], []

    def record_of(same: pd.DataFrame) -> dict:
        medians = same["median_area"]
        usual = float(medians.median())
        sizes = _sizes(same["min_area"].min(), medians.quantile(0.1), usual, medians.quantile(0.9), same["max_area"].max())
        # Shorter blocks drop out as the floor rises, so start a new band there as well as every 3 floors
        floors = int(same["max_floor"].max())
        starts = sorted({*range(1, floors + 1, BAND), *(int(f) + 1 for f in same["max_floor"].unique() if f < floors)})
        b = _bands(same.reset_index(drop=True), service, starts)
        table = _at_sizes(service, b, pd.Series([sizes] * len(b), index=b.index))
        table["band"] = b["band"].to_numpy()[table["at"]]
        bands = [{"price": [], "low": [], "high": []} for _ in starts]
        for (band, size), every in table.groupby(["band", "floor_area_sqm"]):
            low, high = range_across(every)
            middle = every.iloc[every["price"].argsort().iloc[(len(every) - 1) // 2]]
            for key, value in (("price", middle["price"]), ("low", low), ("high", high)):
                bands[band][key] += _hundreds([value])
            if size == round(usual, 1):
                leases = b.loc[every["at"], "remaining_lease_yrs"]
                bands[band] |= {"blocks": len(every), "leases": [round(leases.min()), round(leases.max())]}
                middle_flats.append(b.loc[int(middle["at"])].to_dict() | {"floor_area_sqm": usual})
                stored_bands.append(bands[band])
        return {"sizes": sizes, "usual": usual, "floors": floors, "starts": starts, "notes": [], "bands": bands}

    for name in names:
        kind = "town" if name.endswith(WHOLE_TOWN) else "street"
        for flat_type, same in service.finder._in_place(name).groupby("flat_type"):
            record = {"kind": kind, **record_of(same)}
            by_lease = same.groupby("lease_from")
            if len(by_lease) > 1:  # one more record for each group of blocks with a similar lease
                record["by_lease"] = {int(years): record_of(some) for years, some in by_lease}
            out.append((name, flat_type, record))
    flats = pd.DataFrame(middle_flats)
    lease = flats["remaining_lease_yrs"]
    for band, years, ageing, why in zip(stored_bands, lease, _ageing(service, lease), _reasons(service, flats, say)):
        band |= {"lease": round(float(years), 2), "ageing": ageing.tolist(), "why": _hundreds(why)}
    return out


def common(service: PriceService, reports: Path = Path("reports")) -> dict:
    """What every page needs: the outlook's numbers, scenarios, calculator rules and test scores."""
    o, index = service.outlook, load_real_index(reports / "real_index.json")
    stories = what_if([], o.real_growth, index)  # names and stories, without prices
    for story, (start, _) in zip(stories, SCENARIOS.values()):
        story["change"] = round(index[start + YEARS] - index[start] - o.real_growth * YEARS, 6)
    return {
        "month": service.data_up_to, "abbreviations": ABBREVIATIONS, "reasons": REASON_NAMES,
        "outlook": {
            "years": list(HORIZONS), "inflation": float(o.inflation), "growth": float(o.real_growth),
            "usual": [float(o.usual_ageing[h]) for h in HORIZONS],
            "spread": [Z80 * math.hypot(o.market_sd[h], o.flat_sd[h]) for h in HORIZONS],
        },
        "scenarios": stories,
        "profit": {
            "duty": {y: [[None if math.isinf(size) else size, rate] for size, rate in bands] for y, bands in profit.STAMP_DUTY.items()},
            "buyers": profit.BUYERS,
            "loans": profit.LOANS, "mortgage_duty": profit.MORTGAGE_DUTY, "mortgage_duty_cap": profit.MORTGAGE_DUTY_CAP,
            "gst": profit.GST, "cpf_rate": profit.CPF_RATE, "min_years": profit.MIN_YEARS, "max_loan": profit.MAX_LOAN,
            "first_year": profit.FIRST_YEAR, "max_loan_before": profit.MAX_LOAN_BEFORE, "grid_ahead": profit.GRID_AHEAD,
            "bank_min_cash": profit.BANK_MIN_CASH, "grid_years": profit.GRID_YEARS, "grid_rates": profit.GRID_RATES,
            "intro_years": profit.INTRO_YEARS, "checked": profit.CHECKED,
        },
        "record": track_record(reports),
    }


def _past_sales(service: PriceService) -> dict[str, dict]:
    """Address -> flat type -> [months since Jan 2017, lowest floor of the band, sqm, price], latest first."""
    s = service.sales.sort_values("month", ascending=False, kind="stable")
    out: dict[str, dict] = {}
    months = (s["month"].dt.year - 2017) * 12 + s["month"].dt.month - 1
    for address, flat_type, month, floors, area, price in zip(
            s["address"].astype(str), s["flat_type"].astype(str), months, s["floors"].astype(str), s["area"], s["price"]):
        out.setdefault(address, {}).setdefault(flat_type, []).append([month, int(floors[:2]), round(float(area), 1), price])
    return out


def build(service: PriceService, out: Path, towns: list[str] | None = None, say=print) -> None:
    """Write the data for the whole site, or for some towns while trying things out."""
    flats = service.finder.every_flat()
    if towns:
        flats = flats[flats["town"].isin(towns)].reset_index(drop=True)
    say(f"{len(flats):,} flat types in blocks")
    records = blocks(service, flats, say)
    road_town = flats.drop_duplicates("road").set_index("road")["town"]
    sold_roads = [r for r in road_town.index if r in service.finder.by_road]
    sold_towns = sorted(flats["town"].unique())
    files = {t: {"notes": [], "flats": {}} for t in sold_towns}
    for (block, road, flat_type), record in zip(flats[["block", "road", "flat_type"]].itertuples(index=False), records):
        files[road_town[road]]["flats"].setdefault(f"{block} {road}", {})[flat_type] = record
    for name, flat_type, record in places(service, [t + WHOLE_TOWN for t in sold_towns] + [r + ANY_BLOCK for r in sold_roads], say):
        town = name.removesuffix(WHOLE_TOWN) if name.endswith(WHOLE_TOWN) else road_town[name.removesuffix(ANY_BLOCK)]
        files[town]["flats"].setdefault(name, {})[flat_type] = record

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    sales = _past_sales(service)

    def save(name: str, data: dict) -> None:
        (out / name).write_text(json.dumps(data, separators=(",", ":")))

    for town, data in files.items():
        for types in data["flats"].values():
            for record in types.values():  # the same few warnings repeat, so store each one once
                for note in record["notes"]:
                    if note not in data["notes"]:
                        data["notes"].append(note)
                record["notes"] = [data["notes"].index(n) for n in record["notes"]]
        save(f"{slug(town)}.json", data)
        save(f"{slug(town)}-sales.json", {a: sales[a] for a in data["flats"] if a in sales})
    streets = flats.drop_duplicates(["road", "block"]).groupby("road", sort=True)["block"].agg(list)
    save("index.json", common(service) | {
        "towns": [[t, slug(t)] for t in sold_towns],
        "streets": [[road, sold_towns.index(road_town[road]), road in service.finder.by_road, found] for road, found in streets.items()],
    })
