"""How well are listings read? Compares the readers field by field.

    python evals/run_listings.py --reader rules
    python evals/run_listings.py --reader claude --split dev      # while changing the prompt
    python evals/run_listings.py --reader claude --split test     # the score to report

The listings are made up around real blocks, so no listing site was copied.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgprice.geocode import normalise_road  # noqa: E402
from sgprice.listing import MODEL, Listing, ReadFailed, area_in_sqm, read_with_claude, read_with_rules  # noqa: E402

CASES = ROOT / "evals/listings.jsonl"
RESULTS = ROOT / "reports/listing_reader.json"
FIELDS = ["kind", "block", "street", "flat_type", "floor", "floor_level", "area", "asking_price", "highlights"]
NEEDED = ["block", "street", "flat_type", "floor", "floor_level", "area"]  # what changes the price estimate
PRICES = {"claude-opus-5-6": (4, 20), "claude-sonnet-5-6": (2, 10), "claude-haiku-5-5": (0.1, 0.5)}  # US$ per million tokens


def load_cases(split: str = "all") -> list[dict]:
    cases = [json.loads(line) for line in CASES.read_text().splitlines()]
    return [c for c in cases if split == "all" or c["id"].startswith(split)]


def grade(got: Listing, expected: dict) -> dict[str, bool]:
    """Exact match on each field, allowing for street spelling and rounding of size."""
    area = area_in_sqm(got)
    same_area = area == expected["area"] if None in (area, expected["area"]) else abs(area - expected["area"]) <= 1
    values = got.model_dump() | {
        "block": got.block and got.block.upper().replace(" ", ""),
        "street": normalise_road(got.street) if got.street else None,
        "highlights": sorted(set(got.highlights)),
    }
    return {f: same_area if f == "area" else values[f] == expected[f] for f in FIELDS}


def summarise(rows: list[dict]) -> dict:
    n = len(rows)
    stated = {f: [r for r in rows if r["expected"][f] not in (None, [])] for f in FIELDS}
    silent = {f: [r for r in rows if r["expected"][f] in (None, [])] for f in FIELDS}
    return {
        "listings": n,
        "ready_to_price_pct": round(100 * sum(all(r["grades"][f] for f in NEEDED) for r in rows) / n, 1),
        "all_fields_right_pct": round(100 * sum(all(r["grades"].values()) for r in rows) / n, 1),
        # [right, out of]: found when the text says it, and left blank when it does not
        "found": {f: [sum(r["grades"][f] for r in stated[f]), len(stated[f])] for f in FIELDS},
        "left_blank": {f: [sum(r["grades"][f] for r in silent[f]), len(silent[f])] for f in FIELDS if silent[f]},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader", choices=["rules", "claude"], required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--save", action="store_true", help=f"record the scores in {RESULTS.relative_to(ROOT)}")
    args = parser.parse_args()
    client = None
    if args.reader == "claude":
        import anthropic

        client = anthropic.Anthropic()

    def run(case: dict) -> dict:
        started, cost = time.time(), 0.0
        try:
            if client:
                got, usage = read_with_claude(case["text"], client, args.model)
                per_in, per_out = PRICES.get(args.model, (0, 0))
                cost = (usage.input_tokens * per_in + usage.output_tokens * per_out) / 1e6
            else:
                got = read_with_rules(case["text"])
            grades, answer, error = grade(got, case["expected"]), got.model_dump(), None
        except ReadFailed as exc:  # a failed read counts as wrong, it is not dropped
            grades, answer, error = dict.fromkeys(FIELDS, False), None, str(exc)
        return case | {"grades": grades, "got": answer, "error": error, "cost": cost, "seconds": time.time() - started}

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(run, load_cases(args.split)))
    for r in rows:
        wrong = [f"{f}: wanted {r['expected'][f]!r}, got {(r['got'] or {}).get(f)!r}" for f in FIELDS if not r["grades"][f]]
        if wrong:
            print(r["id"], r["error"] or "", "; ".join(wrong))
    summary = summarise(rows)
    summary["failed_calls"] = sum(r["error"] is not None for r in rows)
    if client:
        seconds = sorted(r["seconds"] for r in rows)
        summary |= {"us_cents_per_listing": round(100 * sum(r["cost"] for r in rows) / len(rows), 3),
                    "median_seconds": round(seconds[len(seconds) // 2], 1)}
    print(json.dumps(summary, indent=1))
    if args.save:
        saved = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
        saved[f"{args.model if client else 'rules'} / {args.split}"] = summary
        RESULTS.write_text(json.dumps(saved, indent=1) + "\n")


if __name__ == "__main__":
    main()
