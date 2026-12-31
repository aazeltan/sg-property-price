"""The instant website must give the same answers as the live app."""
import json
import math
import shutil
import subprocess
from copy import copy
from pathlib import Path

import pytest

from sgprice.flats import FlatFinder
from sgprice.profit import Plan, by_year_and_rate, if_sold_for, outlook_at, so_far, target
from sgprice.site import build, common, places, slug

SITE = Path(__file__).parents[1] / "site"
ROAD = "BEDOK NORTH AVENUE 1"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js to run the page's code")


@pytest.fixture(scope="module")
def data(service, tmp_path_factory):
    out = tmp_path_factory.mktemp("site") / "data"
    build(service, out, say=lambda text: None)
    return {f.stem: json.loads(f.read_text()) for f in out.glob("*.json")}


def run_js(tmp_path, body: str, given: dict):
    """Run `body` with site/sums.js loaded as S and `given` as G, and return its result."""
    shutil.copy(SITE / "sums.js", tmp_path / "sums.mjs")
    (tmp_path / "given.json").write_text(json.dumps(given))
    (tmp_path / "run.mjs").write_text(
        "import * as S from './sums.mjs'; import {readFileSync} from 'node:fs';\n"
        "const G = JSON.parse(readFileSync(new URL('./given.json', import.meta.url)));\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));")
    done = subprocess.run(["node", "run.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def files_of(data: dict) -> dict:
    """Every address on the site, whichever town's file it is in."""
    return {a: types for name, d in data.items() if name != "index" and not name.endswith("-sales") for a, types in d["flats"].items()}


def test_every_block_street_and_town_is_on_the_site(service, data):
    # A road in two towns would need its blocks in two files; the real data has none, the made-up data does
    assert set(service.finder.addresses()) <= set(files_of(data))
    assert {p for p in service.finder.places() if "WHOLE TOWN" in p} <= set(files_of(data))
    listed = {f"{block} {road}" for road, _, _, blocks in data["index"]["streets"] for block in blocks}
    assert listed == set(service.finder.addresses())


def test_notes_and_past_sales_match_the_app(service, data):
    notes = {a: [d["notes"][n] for n in types["4 ROOM"]["notes"]] for name, d in data.items()
             if name != "index" and not name.endswith("-sales") for a, types in d["flats"].items() if "4 ROOM" in types}
    assert notes[f"3 {ROAD}"] == service.value(f"3 {ROAD}", "4 ROOM", 2)["warnings"]
    assert "No 4 ROOM has resold in this block yet" in notes[f"3A {ROAD}"][0]
    sales = next(d[f"3 {ROAD}"]["4 ROOM"] for name, d in data.items() if name.endswith("-sales") and f"3 {ROAD}" in d)
    expected = service.value(f"3 {ROAD}", "4 ROOM", 2)["past_sales"]
    shown = [(f"{2017 + m // 12}-{m % 12 + 1:02}", f"{floor:02} TO {floor + 2:02}", area, price) for m, floor, area, price in sales]
    assert sorted(shown) == sorted((s["month"], s["floors"], s["area"], s["price"]) for s in expected)
    assert [s[0] for s in shown] == [s["month"] for s in expected]  # latest first


@needs_node
@pytest.mark.parametrize(("address", "flat_type", "floor", "area"), [
    (f"3 {ROAD}", "4 ROOM", 10, None), (f"3 {ROAD}", "4 ROOM", 1, 87.0), (f"3A {ROAD}", "4 ROOM", 20, None),
    ("BEDOK (WHOLE TOWN)", "4 ROOM", 5, None), (f"{ROAD} (ANY BLOCK)", "5 ROOM", 12, None),
])
def test_page_gives_the_same_answer_as_the_app(service, data, tmp_path, address, flat_type, floor, area):
    record = files_of(data)[address][flat_type]
    page = run_js(tmp_path, "return S.valueOf(G.record, G.floor, G.area, G.common)",
                  {"record": record, "floor": floor, "area": area or record["usual"], "common": data["index"]})
    app = service.value(address, flat_type, floor, area)
    near = lambda x: pytest.approx(x, abs=450)  # noqa: E731  stored to the nearest $100, eight reasons at a time
    assert {k: near(v) for k, v in app["price"].items()} == page["price"]
    assert sum(v for _, v in page["reasons"]) + page["average"] == pytest.approx(page["price"]["price"])
    if area is None:
        assert {k: near(v) for k, v in app["reasons"].items()} == dict(page["reasons"])
    for a, b in zip(app["outlook"], page["outlook"], strict=True):
        for key in ("low", "mid", "high"):
            assert b[key] == pytest.approx(a[key], rel=0.003)
            assert b["real"][key] == pytest.approx(a[f"real_{key}"], rel=0.003)
        for key in ("inflation", "market", "ageing"):
            assert b["effects"][key] == near(a[f"{key}_effect"])
        assert round(b["leaseThen"]) == a["lease_then"]
    for a, b in zip(app["what_if"], page["whatIf"], strict=True):
        assert (a["name"], a["story"], a["past_real_growth_pct"]) == (b["name"], b["story"], b["past_real_growth_pct"])
        assert [p["price"] for p in b["prices"]] == [pytest.approx(p["price"], rel=0.003) for p in a["prices"]]
    if app["place"]:
        assert (page["blocks"], page["leases"]) == (app["place"]["blocks"], app["place"]["lease_years_left"])


@needs_node
def test_a_street_drops_blocks_that_are_not_tall_enough(sales, buildings, service, tmp_path):
    heights = buildings.assign(max_floor=[5 + i % 7 for i in range(len(buildings))])
    uneven = copy(service)
    uneven.finder = FlatFinder(sales, heights)
    place = f"{ROAD} (ANY BLOCK)"
    record = next(r for name, flat_type, r in places(uneven, [place], say=lambda text: None) if flat_type == "4 ROOM")
    floors = range(1, record["floors"] + 1)
    page = run_js(tmp_path, "return G.floors.map((f) => S.valueOf(G.record, f, G.record.usual, G.common))",
                  {"record": record, "floors": list(floors), "common": common(uneven)})
    app = [uneven.value(place, "4 ROOM", floor) for floor in floors]
    assert [p["blocks"] for p in page] == [a["place"]["blocks"] for a in app]
    assert len({p["blocks"] for p in page}) > 3
    for p, a in zip(page, app):
        assert p["price"] == {k: pytest.approx(v, abs=100) for k, v in a["price"].items()}


@needs_node
def test_lease_choice_matches_the_app(service, data, tmp_path):
    place = f"{ROAD} (ANY BLOCK)"
    groups = files_of(data)[place]["4 ROOM"]["by_lease"]
    assert [int(k) for k in groups] == list(service.finder.options(place)["flat_types"]["4 ROOM"]["leases"])
    page = run_js(tmp_path, "return Object.values(G.groups).map((r) => S.valueOf(r, 5, r.usual, G.common))", {"groups": groups, "common": data["index"]})
    for lease, got in zip(groups, page, strict=True):
        app = service.value(place, "4 ROOM", 5, lease_from=int(lease))
        assert got["price"] == {k: pytest.approx(v, abs=100) for k, v in app["price"].items()}
        assert (got["blocks"], got["leases"]) == (app["place"]["blocks"], app["place"]["lease_years_left"])


PLANS = [
    Plan(price=600_000), Plan(price=1_234_567, years=5, loan="Bank loan", first_rate=0.02, later_rate=0.045, loan_years=30, cpf_share=0.5),
    Plan(price=450_000, years=30, loan="No loan", buyer="Citizen who already owns a home", renovation=50_000),
    Plan(price=800_000, years=17, loan_share=0.4, monthly_costs=90, monthly_rent_saved=2_500, profit=100_000, loan_years=10),
    Plan(price=100_000, years=30, monthly_rent_saved=6_000), Plan(price=700_000, first_rate=0, later_rate=0, buyer="Permanent residents: only home"),
    Plan(price=420_000, bought=2016, held=10, years=10, loan_share=0.9, renovation=20_000, buyer="Citizen who already owns a home"),
    Plan(price=1_500_000, bought=2021, held=5, years=9, loan="Bank loan", first_rate=0.012, later_rate=0.03, rate_ahead=0.02, monthly_costs=90),
    Plan(price=300_000, bought=2001, held=25, years=28, loan_years=20), Plan(price=600_000, bought=2025, held=1, years=5, rate_ahead=0.04),
]


@needs_node
def test_calculator_matches_python(data, tmp_path):
    value = {"price": {"low": 5e5, "price": 6e5, "high": 7e5},
             "outlook": [{"years": 5, "low": 5e5, "mid": 7e5, "high": 9e5}, {"years": 10, "low": 6e5, "mid": 8e5, "high": 1.1e6}]}
    page = run_js(tmp_path, """return {
        plans: G.plans.map((p) => ({ target: S.target(p, G.rules), so_far: S.soFar(p, G.rules), sold: S.ifSoldFor(p, 777777, G.rules), grid: S.byYearAndRate(p, 'beat_savings', G.rules) })),
        ahead: [5, 7, 10, 11].map((y) => S.outlookAt(G.value, y)) }""",
        {"plans": [p.model_dump() for p in PLANS], "rules": data["index"]["profit"], "value": value})
    for plan, got in zip(PLANS, page["plans"], strict=True):
        want = target(plan)
        costs = so_far(plan)
        assert got["so_far"].pop("costs") == {k: pytest.approx(v, abs=0.01) for k, v in costs.pop("costs").items()}
        assert got["so_far"] == {k: pytest.approx(v, abs=0.01) for k, v in costs.items()}
        assert got["target"].pop("costs") == {k: pytest.approx(v, abs=0.01) for k, v in want["costs"].items()}
        assert got["target"] == {k: pytest.approx(want[k], abs=0.01) for k in got["target"]}
        assert got["sold"] == {k: pytest.approx(v, abs=0.01) for k, v in if_sold_for(plan, 777_777).items()}
        cells = [(row["years"], cell["rate"], cell["sale"]) for row in got["grid"] for cell in row["sales"]]
        assert cells == [(c["years"], c["rate"], pytest.approx(c["sale"], abs=0.01)) for c in by_year_and_rate(plan, "beat_savings")]
    for years, got in zip((5, 7, 10, 11), page["ahead"], strict=True):
        assert got == (None if years > 10 else pytest.approx(outlook_at(value, years)))


@needs_node
@pytest.mark.parametrize(("typed", "first"), [
    ("blk 3a bedok nth ave 1", f"3A {ROAD}"), ("bedok", "BEDOK (WHOLE TOWN)"), ("3 bedok", f"3 {ROAD}"), ("bna1 3", None), ("zzz", None),
])
def test_search_understands_shortcuts(tmp_path, data, typed, first):
    names = ["BEDOK (WHOLE TOWN)", f"{ROAD} (ANY BLOCK)", f"3 {ROAD}", f"3A {ROAD}", f"30 {ROAD}"]
    kinds = ["town", "street", "block", "block", "block"]
    places = [{"name": n, "kind": k, "words": n.replace("(", "").replace(")", "").split(), "initials": "-"} for n, k in zip(names, kinds)]
    found = run_js(tmp_path, "return S.search(G.typed, G.places, G.short).map((p) => p.name)",
                   {"typed": typed, "places": places, "short": data["index"]["abbreviations"]})
    assert (found[0] if found else None) == first


def test_site_data_is_valid_json_and_named_safely(data):
    assert slug("KALLANG/WHAMPOA") == "kallang-whampoa"
    assert not any(isinstance(v, float) and math.isnan(v) for v in data["index"]["outlook"]["spread"])
    assert data["index"]["profit"]["duty"]["2023"][-1][0] is None  # JSON has no infinity


def test_home_page_quotes_the_latest_scores():
    root = Path(__file__).parent.parent
    home = (root / "site/index.html").read_text()
    scores = json.loads((root / "reports/price_model.json").read_text())
    assert f"{scores['sales']:,} sales in {scores['period'][1][:4]}" in home
    for method in ("model", "recent_sales", "linear"):
        assert f">{scores[method]['mape']:.2f}%<" in home


def test_the_site_needs_no_server():
    config = json.loads((SITE.parent / "vercel.json").read_text())
    assert "functions" not in config and not (SITE.parent / "api").exists()
    assert "/api/" not in (SITE / "app.js").read_text()


def test_map_page_copies_match():
    page = (SITE.parent / "src/sgprice/web/price_map.html").read_text()
    assert (SITE / "map/index.html").read_text() == page
    assert (SITE.parent / "data/processed/price_map/index.html").read_text() == page


def test_example_flats_exist():
    index = json.loads((SITE / "data/index.json").read_text())
    streets = {road: blocks for road, _, _, blocks in index["streets"]}
    assert "684B" in streets["CHOA CHU KANG CRESCENT"] and "1D" in streets["CANTONMENT ROAD"] and "ANG MO KIO AVENUE 3" in streets
    assert "BISHAN" in [town for town, _ in index["towns"]]
