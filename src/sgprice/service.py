"""Everything the app can answer about one flat. The web page and the API both use this."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pandas as pd

from sgprice.flats import FlatFinder, UnknownFlat
from sgprice.geocode import normalise_road
from sgprice.listing import Listing, ReadFailed, check, connect, read_with_claude, read_with_rules
from sgprice.model import PriceModel
from sgprice.outlook import Outlook
from sgprice.scenarios import load_real_index, what_if

log = logging.getLogger(__name__)
MODEL_PATH = Path("models/price_model.joblib")
REPORTS = Path("reports")
SALES_SHOWN_FROM = 2017
FEW_LEASE_DATA = 45  # few flats have sold with a shorter lease than this
UNUSUAL_SIZE = 0.15  # flag sizes this far outside what the block has sold


class PriceService:
    """A trained model plus what the app needs around it, saved as one file."""

    def __init__(self, model: PriceModel, outlook: Outlook, finder: FlatFinder, sales: pd.DataFrame):
        self.model, self.outlook, self.finder = model, outlook, finder
        recent = sales[sales["year"] >= SALES_SHOWN_FROM]
        roads = {s: normalise_road(s) for s in recent["street_name"].unique()}
        self.sales = pd.DataFrame({
            "address": (recent["block"].astype(str) + " " + recent["street_name"].map(roads)).astype("category"),
            "flat_type": recent["flat_type"].astype(str).astype("category"),
            "month": recent["month"],
            "floors": recent["storey_range"].astype(str).astype("category"),
            "area": recent["floor_area_sqm"].astype("float32"),
            "price": recent["resale_price"].astype("int32"),
        }).reset_index(drop=True)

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

    def value(self, address: str, flat_type: str, floor: int, area: float | None = None) -> dict:
        """Price today, reasons, outlook, past sales and warnings. Raises UnknownFlat."""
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
        past = self.sales[(self.sales["address"] == name) & (self.sales["flat_type"] == f["flat_type"])]
        return {
            "flat": {
                "address": name, "town": f["town"], "flat_type": f["flat_type"], "floor": floor,
                "area_sqm": float(f["floor_area_sqm"]), "lease_years_left": round(float(f["remaining_lease_yrs"]), 1),
                "nearest_mrt": re.sub(r"\s*(MRT|LRT)?\s*STATION.*$", "", f["nearest_mrt"], flags=re.I), "mrt_km": round(float(f["dist_mrt_km"]), 2),
            },
            "market_month": self.data_up_to,
            "price": {k: round(float(price[k])) for k in ("price", "low", "high")},
            "average_flat": round(float(average)),
            "reasons": {k: round(float(v)) for k, v in reasons.sort_values(key=abs, ascending=False).items()},
            "outlook": horizons,
            "what_if": what_if(horizons, self.outlook.real_growth, load_real_index()),
            "past_sales": [
                {"month": f"{r.month:%Y-%m}", "floors": r.floors, "area": float(r.area), "price": int(r.price)}
                for r in past.sort_values("month", ascending=False).itertuples()
            ],
            "warnings": self._warnings(f, bool(len(past))),
        }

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
