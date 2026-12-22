"""Price one flat:

    python predict.py "684B Choa Chu Kang Cres" "4 ROOM" --floor 8 --area 90
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.service import PriceService, UnknownFlat  # noqa: E402


def dollars(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.0f}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("address", help="block and street, e.g. '684B Choa Chu Kang Cres'")
    parser.add_argument("flat_type", help="e.g. '4 ROOM' or EXECUTIVE")
    parser.add_argument("--floor", type=int, required=True)
    parser.add_argument("--area", type=float, help="square metres; default is the block's median size")
    args = parser.parse_args()

    try:
        v = PriceService.load().value(args.address, args.flat_type, args.floor, args.area)
    except UnknownFlat as exc:
        sys.exit(str(exc))
    f, p = v["flat"], v["price"]
    print(f"{f['address']}, {f['flat_type']}, {f['area_sqm']:.0f} sqm, {f['lease_years_left']:.0f} years of lease left")
    for warning in v["warnings"]:
        print(f"Note: {warning}")
    print(f"\n${p['price']:,}   likely ${p['low']:,} to ${p['high']:,}   ({v['market_month']} market)\n")
    print(f"{'Average flat sold':20} {'$' + format(v['average_flat'], ','):>10}")
    for reason, effect in v["reasons"].items():
        print(f"{reason:20} {dollars(effect):>10}")

    print("\nOutlook: scenarios from past market swings, not a promise")
    for o in v["outlook"]:
        print(f"\nIn {o['years']} years   weak ${o['low']:,}   middle ${o['mid']:,}   strong ${o['high']:,}")
        print(f"  in today's money  ${o['real_low']:,}, ${o['real_mid']:,}, ${o['real_high']:,}")
        print(f"  middle: inflation {dollars(o['inflation_effect'])}, market above inflation {dollars(o['market_effect'])}, "
              f"lease down to {o['lease_then']} years {dollars(o['ageing_effect'])}")


if __name__ == "__main__":
    main()
