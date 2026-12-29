"""Work out every price in advance for the instant website in site/:

    python build_site.py                    # everything, about 30 minutes
    python build_site.py --towns SERANGOON  # some towns only, to try things out
    python -m http.server -d site           # look at it on http://localhost:8000
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.service import PriceService  # noqa: E402
from sgprice.site import build  # noqa: E402

SITE = Path(__file__).parent / "site"
MAP_DIR = Path("data/processed/price_map")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--towns", nargs="+", metavar="TOWN")
    args = parser.parse_args()
    build(PriceService.load(), SITE / "data", args.towns, lambda text: print(text, flush=True))
    shutil.copytree(MAP_DIR, SITE / "map", dirs_exist_ok=True)
    files = list((SITE / "data").glob("*.json"))
    print(f"Saved {len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
