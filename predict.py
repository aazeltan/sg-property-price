"""Price one flat:

    python predict.py "406 Ang Mo Kio Ave 10" "4 ROOM" --floor 11 --area 92
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.flats import UnknownFlat  # noqa: E402
from sgprice.model import PriceModel  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("address", help="block and street, e.g. '406 Ang Mo Kio Ave 10'")
    parser.add_argument("flat_type", help="e.g. '4 ROOM' or EXECUTIVE")
    parser.add_argument("--floor", type=int, required=True)
    parser.add_argument("--area", type=float, help="square metres; default is the block's usual size")
    args = parser.parse_args()

    model = PriceModel.load(Path("models/price_model.joblib"))
    block, _, street = args.address.strip().partition(" ")
    try:
        flat = model.finder.find(block, street, args.flat_type, args.floor, args.area)
    except UnknownFlat as exc:
        sys.exit(str(exc))
    price, why, f = model.predict(flat).iloc[0], model.explain(flat).iloc[0], flat.iloc[0]
    print(f"{f['block']} {f['street_name']}, {f['flat_type']}, {f['floor_area_sqm']:.0f} sqm, "
          f"{f['remaining_lease_yrs']:.0f} years of lease left")
    print(f"\n${price['price']:,.0f}   likely ${price['low']:,.0f} to ${price['high']:,.0f}   ({model.last_month:%b %Y} market)\n")
    print(f"{'Average flat sold':20} ${why['average flat']:>10,.0f}")
    for reason, dollars in why.drop("average flat").sort_values(key=abs, ascending=False).items():
        print(f"{reason:20} {'+' if dollars >= 0 else '-'}${abs(dollars):>10,.0f}")


if __name__ == "__main__":
    main()
