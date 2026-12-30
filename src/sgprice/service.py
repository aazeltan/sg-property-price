"""Everything the app can answer about one flat. The web page and the API both use this."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from sgprice.flats import WHOLE_TOWN, FlatFinder, UnknownFlat, is_place, plain_text
from sgprice.geocode import normalise_road
from sgprice.listing import Listing, ReadFailed, check, connect, read_with_claude, read_with_rules
from sgprice.model import PriceModel
from sgprice.outlook import Z80, Outlook
from sgprice.scenarios import load_real_index, what_if

log = logging.getLogger(__name__)
ROOT = Path(__file__).parents[2]  # so it works wherever it is started from
MODEL_PATH = ROOT / "models/price_model.joblib"
REPORTS = ROOT / "reports"
SALES_SHOWN_FROM = 2017
FEW_LEASE_DATA = 45  # few flats have sold with a shorter lease than this
PLACE_SALES_SHOWN = 300  # a town has thousands: enough dots to see the pattern
UNUSUAL_SIZE = 0.15  # flag sizes this far outside what the block has sold


def range_across(prices: pd.DataFrame) -> tuple[float, float]:
    """An 80% range when the block is unknown: blocks differ, and each block's price is uncertain.

    Spreads every block's estimate over its own range, puts them together and
    takes the middle 80%.
    """
    mid = np.log(prices["price"].to_numpy())[:, None]
    below = mid - np.log(prices["low"].to_numpy())[:, None]
    above = np.log(prices["high"].to_numpy())[:, None] - mid
    z = NormalDist().inv_cdf
    steps = np.array([z((i + 0.5) / 40) for i in range(40)]) / Z80
    pooled = mid + np.where(steps < 0, below, above) * steps
    low, high = np.quantile(pooled, [0.1, 0.9])
    return float(np.exp(low)), float(np.exp(high))


class PriceService:
    """A trained model plus what the app needs around it, saved as one file."""

    def __init__(self, model: PriceModel, outlook: Outlook, finder: FlatFinder, sales: pd.DataFrame):
        self.model, self.outlook, self.finder = model, outlook, finder
        recent = sales[sales["year"] >= SALES_SHOWN_FROM]
        roads = {s: normalise_road(s) for s in recent["street_name"].unique()}
        self.sales = plain_text(pd.DataFrame({
            "address": (recent["block"].astype(str) + " " + recent["street_name"].map(roads)).astype("category"),
            "flat_type": recent["flat_type"].astype(str).astype("category"),
            "month": recent["month"],
            "floors": recent["storey_range"].astype(str).astype("category"),
            "area": recent["floor_area_sqm"].astype("float32"),
            "price": recent["resale_price"].astype("int32"),
        }).reset_index(drop=True))

    save = PriceModel.save

    @staticmethod
    def load(path: Path = MODEL_PATH) -> PriceService:
        return PriceModel.load(path)

    @property
    def data_up_to(self) -> str:
        return f"{self.model.last_month:%b %Y}"

    def read_listing(self, text: str) -> dict:
        """What a pasted listing says, what to pre-fill and what to ask. Never raises for odd text."""
        client = connect()
        reader = "rules"
        if client:
            try:
                listing, usage = read_with_claude(text, client)
                reader = "claude"
                log.info("listing read: %s tokens in, %s out", usage.input_tokens, usage.output_tokens)
            except ReadFailed as exc:  # a worse reading beats an error page
                log.warning("listing reader fell back to rules: %s", exc)
        if reader == "rules":
            listing = read_with_rules(text)
        return {"read_by": reader, "listing": listing.model_dump(), "draft": self.check_listing(listing)}

    def check_listing(self, listing: Listing | dict, chosen: str | None = None) -> dict:
        return check(Listing.model_validate(listing), self.finder, chosen).model_dump()

    @staticmethod
    def compare_asking(asking: int, price: dict) -> dict:
        """Where an asking price sits against the estimate and its range."""
        position = "above" if asking > price["high"] else "below" if asking < price["low"] else "inside"
        return {"asking_price": asking, "gap": asking - price["price"],
                "gap_pct": round(100 * (asking / price["price"] - 1), 1), "against_range": position}

    def value(self, address: str, flat_type: str, floor: int, area: float | None = None, lease_from: int | None = None) -> dict:
        """Price today, reasons, outlook, past sales and warnings. Raises UnknownFlat.

        `address` is a block, or a street or town from `FlatFinder.places()`. For a place, the answer
        is the block with the median price, with a range covering all its blocks. `lease_from` narrows a
        place to blocks with that many years left (70 means 70 to 79). An exact block has its own lease.
        """
        place = None
        if is_place(address):
            flats = self.finder.find_all(address, flat_type, floor, area, lease_from)
            every = self.model.predict(flats)
            middle = every["price"].argsort().iloc[(len(every) - 1) // 2]
            flat, prices = flats.iloc[[middle]], every.iloc[[middle]].copy()
            prices["low"], prices["high"] = range_across(every)
            lease = flats["remaining_lease_yrs"]
            place = {"kind": "town" if address.strip().upper().endswith(WHOLE_TOWN) else "street", "lease_from": lease_from,
                     "blocks": len(flats), "cheapest": round(float(every["price"].min())),
                     "dearest": round(float(every["price"].max())),
                     "lease_years_left": [round(float(lease.min())), round(float(lease.max()))]}
        else:
            flat = self.finder.find(address, flat_type, floor, area)
            prices = self.model.predict(flat)
        f, price = flat.iloc[0], prices.iloc[0]
        reasons = self.model.explain(flat).iloc[0]
        average = reasons.pop("average flat")
        ahead = self.outlook.forecast(flat, prices)
        horizons = [
            {k: int(v) if k == "years" else round(float(v)) for k, v in row.items()} for row in ahead.to_dict("records")
        ]
        name = f"{f['block']} {f['road']}"
        past = self._past_sales(address if place else name, f["flat_type"], lease_from)
        if place:
            name = address.strip().upper()
        return {
            "flat": {
                "address": name, "town": f["town"], "flat_type": f["flat_type"], "floor": floor,
                "area_sqm": float(f["floor_area_sqm"]), "lease_years_left": round(float(f["remaining_lease_yrs"]), 1),
                "nearest_mrt": self.mrt_name(f["nearest_mrt"]), "mrt_km": round(float(f["dist_mrt_km"]), 2),
            },
            "place": place,  # None for an exact block
            "market_month": self.data_up_to,
            "price": {k: round(float(price[k])) for k in ("price", "low", "high")},
            "average_flat": round(float(average)),
            "reasons": {k: round(float(v)) for k, v in reasons.sort_values(key=abs, ascending=False).items()},
            "outlook": horizons,
            "what_if": what_if(horizons, self.outlook.real_growth, load_real_index()),
            "past_sales": [
                {"month": f"{r.month:%Y-%m}", "address": r.address, "floors": r.floors, "area": float(r.area), "price": int(r.price)}
                for r in past.sort_values("month", ascending=False).itertuples()
            ],
            "warnings": self._warnings(f, bool(len(past))),
        }

    def _past_sales(self, address: str, flat_type: str, lease_from: int | None = None) -> pd.DataFrame:
        sales = self.sales[self.sales["flat_type"] == flat_type]
        if not is_place(address):
            return sales[sales["address"] == address]
        blocks = self.finder.blocks_in(address, lease_from)
        sales = sales[sales["address"].isin(blocks)]
        return sales.sample(PLACE_SALES_SHOWN, random_state=0) if len(sales) > PLACE_SALES_SHOWN else sales

    @staticmethod
    def mrt_name(station: str) -> str:
        return re.sub(r"\s*(MRT|LRT)?\s*STATION.*$", "", station, flags=re.I)

    @staticmethod
    def _warnings(f: pd.Series, has_sales: bool) -> list[str]:
        out = []
        if f["borrowed_from"]:
            out.append(f"No {f['flat_type']} has resold in this block yet, so some details come from "
                       f"{f['borrowed_from']}. First sales like this were off by 5 to 6% on average in 2026, usually "
                       "selling for a little more than estimated, and only about 6 in 10 fell in the likely range.")
        elif not has_sales:
            out.append(f"No {f['flat_type']} has sold in this block since {SALES_SHOWN_FROM}.")
        low, high = f["min_area"] * (1 - UNUSUAL_SIZE), f["max_area"] * (1 + UNUSUAL_SIZE)
        if not low <= f["floor_area_sqm"] <= high:
            out.append(f"{f['floor_area_sqm']:.0f} sqm is unusual here: {f['flat_type']} flats sold were "
                       f"{f['min_area']:.0f} to {f['max_area']:.0f} sqm. Check the size.")
        if f["remaining_lease_yrs"] - 10 < FEW_LEASE_DATA:
            out.append("Few flats have sold with a lease as short as this one will have, so the outlook is less certain. "
                       "Buyers may also face CPF and loan limits.")
        return out


def track_record(folder: Path = REPORTS) -> dict:
    """How well the price model and the outlook did on sales they had not seen."""
    price = json.loads((folder / "price_model.json").read_text())
    return {
        "price": {k: price[k] for k in ("sales", "period", "model", "recent_sales", "linear", "range")},
        "outlook": json.loads((folder / "outlook.json").read_text()),
    }


__all__ = ["PriceService", "UnknownFlat", "track_record"]
