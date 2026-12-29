from datetime import date

import numpy as np
import pandas as pd
import pytest

from sgprice.flats import FlatFinder, UnknownFlat
from sgprice.listing import ReadFailed
from sgprice.service import PriceService, range_across

ROAD = "Bedok Nth Ave 1"


def test_finder_fills_in_the_block_facts(finder):
    flat = finder.find("3 Bedok North Avenue 1", "4 room", floor=10).iloc[0]
    assert flat["town"] == "BEDOK" and flat["borrowed_from"] is None
    assert flat["storey_mid"] == 11  # floors 10 to 12
    assert flat["floor_area_sqm"] == 90
    assert flat["remaining_lease_yrs"] == pytest.approx(1983 + 99 - 2024 - 11 / 12)


def test_new_block_borrows_from_a_neighbour_but_keeps_its_own_lease(finder):
    flat = finder.find(f"3A {ROAD}", "4 ROOM", floor=15).iloc[0]
    assert flat["borrowed_from"].endswith("BEDOK NORTH AVENUE 1")
    assert flat["town"] in ("BEDOK", "BISHAN") and flat["max_floor"] == 20
    assert flat["remaining_lease_yrs"] == pytest.approx(2021 + 99 - 2024 - 11 / 12)


def test_new_block_takes_its_size_from_flats_of_its_own_age(sales, buildings):
    # The street only has old 90 sqm blocks; a new block elsewhere in town has 80 sqm flats
    newer = sales[sales["block"] == "3"].assign(
        block="7", street_name="OTHER RD", lease_commence_date=2019, floor_area_sqm=80.0, flat_model="New")
    extra = buildings[buildings["block"] == "3"].assign(block="7", road="OTHER ROAD", year_built=2018)
    finder = FlatFinder(pd.concat([sales, newer]), pd.concat([buildings, extra]))
    flat = finder.find(f"3A {ROAD}", "4 ROOM", floor=5).iloc[0]
    assert (flat["floor_area_sqm"], flat["flat_model"]) == (80, "New")
    assert flat["borrowed_from"].endswith("BEDOK NORTH AVENUE 1")  # the place still comes from the street


@pytest.mark.parametrize(("address", "flat_type", "floor", "message"), [
    (f"3 {ROAD}", "5 ROOM", 2, "only: 4 ROOM"),
    (f"3 {ROAD}", "4 ROOM", 13, "between 1 and 12"),
    (f"999 {ROAD}", "4 ROOM", 2, "current blocks"),
    (f"90 {ROAD}", "4 ROOM", 2, "rental flats"),
    ("1 New Street", "4 ROOM", 2, "no past 4 ROOM sales"),
    ("", "4 ROOM", 2, "current blocks"),
])
def test_finder_says_what_is_wrong(finder, address, flat_type, floor, message):
    with pytest.raises(UnknownFlat, match=message):
        finder.find(address, flat_type, floor)


def test_only_blocks_we_can_price_are_offered(finder):
    offered = finder.addresses()
    assert "3A BEDOK NORTH AVENUE 1" in offered
    assert all(finder.options(address)["flat_types"] for address in offered)
    assert "90 BEDOK NORTH AVENUE 1" not in offered and "1 NEW STREET" not in offered
    # the new block has 3-room flats too, but nothing on the street to compare them with
    assert list(finder.options(f"3A {ROAD}")["flat_types"]) == ["4 ROOM"]


def test_value_adds_up_and_lists_past_sales(service, sales):
    v = service.value(f"3 {ROAD}", "4 ROOM", 5)
    assert v["average_flat"] + sum(v["reasons"].values()) == pytest.approx(v["price"]["price"], abs=5)
    assert len(v["past_sales"]) == (sales["block"] == "3").sum()
    assert v["past_sales"][0]["month"] == "2024-12"
    assert [o["years"] for o in v["outlook"]] == [5, 10]
    assert [p["years"] for p in v["what_if"][0]["prices"]] == [5, 10]
    assert not v["warnings"]


def test_warnings(service):
    assert "No 4 ROOM has resold" in service.value(f"3A {ROAD}", "4 ROOM", 5)["warnings"][0]
    assert "unusual" in service.value(f"3 {ROAD}", "4 ROOM", 5, area=200)["warnings"][0]
    assert "lease as short" in service.value(f"0 {ROAD}", "5 ROOM", 5)["warnings"][-1]  # 54 years left


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)  # tests never call the real API


def test_reader_falls_back_when_the_ai_fails(service, monkeypatch):
    def broken(*args):
        raise ReadFailed("overloaded")

    monkeypatch.setattr("sgprice.service.connect", lambda: object())
    monkeypatch.setattr("sgprice.service.read_with_claude", broken)
    found = service.read_listing(f"Blk 3 {ROAD}, 4 room")
    assert found["read_by"] == "rules" and found["draft"]["address"] == "3 BEDOK NORTH AVENUE 1"


def test_asking_price_against_the_range():
    price = {"price": 500_000, "low": 480_000, "high": 520_000}
    assert PriceService.compare_asking(550_000, price) == {
        "asking_price": 550_000, "gap": 50_000, "gap_pct": 10.0, "against_range": "above"}
    assert PriceService.compare_asking(510_000, price)["against_range"] == "inside"
    assert PriceService.compare_asking(400_000, price)["against_range"] == "below"


def test_api(service, monkeypatch):
    from fastapi.testclient import TestClient

    import api

    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: service))
    with TestClient(api.app) as client:
        assert client.get("/health").json() == {"status": "ok", "data_up_to": "Dec 2024"}
        good = client.post("/value", json={"address": f"3 {ROAD}", "flat_type": "4 ROOM", "floor": 5})
        assert good.status_code == 200 and good.json()["price"]["low"] < good.json()["price"]["high"]
        missing = client.post("/value", json={"address": "999 Nowhere", "flat_type": "4 ROOM", "floor": 5})
        assert missing.status_code == 404 and "current blocks" in missing.json()["detail"]
        assert client.post("/value", json={"address": "3 X", "flat_type": "4 ROOM", "floor": 0}).status_code == 422
        assert client.get("/flats", params={"address": f"3 {ROAD}"}).json()["max_floor"] == 12
        sale = client.post("/sale-target", json={"price": 600_000, "years": 10}).json()
        assert 600_000 < sale["money_back"] < sale["beat_savings"]
        assert client.post("/sale-target", json={"price": 600_000, "years": 3}).status_code == 422
        read = client.post("/read-listing", json={"text": "Blk 3 Bedok North Ave 1, 4 room, 5th floor, 90 sqm"}).json()
        assert read["read_by"] == "rules" and read["draft"]["questions"] == []
        assert client.post("/read-listing", json={"text": "x" * 7000}).status_code == 422
        assert client.get("/track-record").json()["price"]["sales"] > 0


def test_page(service, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: service))
    page = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    assert not page.exception
    page.selectbox[0].select("3 BEDOK NORTH AVENUE 1").run()
    assert not page.exception
    assert any("today" in m.value for m in page.markdown)
    page.toggle[0].set_value(True).run()
    page.slider[0].set_value(20).run()
    assert not page.exception
    assert any("Plus" in t.label for t in page.toggle) and any("instead of" in m.value for m in page.markdown)


def test_page_fills_the_form_from_a_listing(service, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: service))
    page = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    form = lambda: [n for n in page.number_input if " listing " in (n.key or "")]  # noqa: E731
    page.text_area[0].set_value("Blk 3 Bedok North Ave 1, 4 room, high floor, 88 sqm, renovated, $900k")
    page.button[0].click().run()
    assert not page.exception
    box = next(b for b in page.selectbox if b.key == "address listing")
    assert box.value == "3 BEDOK NORTH AVENUE 1" and page.selectbox[0].value is None
    assert [n.value for n in form()] == [10, 88]
    assert "high floor" in page.info[0].value
    assert any("Asking" in m.value and "above the likely range" in m.value for m in page.markdown)
    # The user's own correction stays, and another block forgets the listing
    form()[0].set_value(4).run()
    assert form()[0].value == 4
    next(b for b in page.selectbox if b.key == "address listing").select("3A BEDOK NORTH AVENUE 1").run()
    assert not page.exception and not any("Asking" in m.value for m in page.markdown)


def test_page_reloads_the_model_when_files_change(service, monkeypatch):
    """The host swaps files under a running app. It once kept an old model and crashed."""
    import os
    from pathlib import Path

    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    st.cache_data.clear()
    loads = []
    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: loads.append(1) or service))
    page = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    page.run()
    assert len(loads) == 1  # normal visits share one copy
    code = Path("src/sgprice/service.py")
    before = code.stat()
    try:
        os.utime(code, ns=(before.st_atime_ns, before.st_mtime_ns + 10**9))
        page.run()
    finally:
        os.utime(code, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert not page.exception and len(loads) == 2


STREET, TOWN = "BEDOK NORTH AVENUE 1 (ANY BLOCK)", "BEDOK (WHOLE TOWN)"


@pytest.mark.parametrize("place", [STREET, TOWN])
def test_price_without_an_exact_block(service, place):
    assert place in service.finder.places()
    options = service.finder.options(place)
    v = service.value(place, "4 ROOM", 5)
    assert options["max_floor"] >= 12 and v["flat"]["address"] == place
    assert v["place"]["cheapest"] <= v["price"]["price"] <= v["place"]["dearest"]
    assert v["price"]["low"] < v["price"]["price"] < v["price"]["high"]
    assert v["average_flat"] + sum(v["reasons"].values()) == pytest.approx(v["price"]["price"], abs=5)
    assert len({s["address"] for s in v["past_sales"]}) > 1


def test_range_is_wider_when_the_block_is_unknown(service):
    one, street = service.value(f"3 {ROAD}", "4 ROOM", 5), service.value(STREET, "4 ROOM", 5)
    width = lambda v: v["price"]["high"] / v["price"]["low"]  # noqa: E731
    assert one["place"] is None and width(street) > width(one)


def test_range_across_one_block_is_its_own_range():
    low, high = range_across(pd.DataFrame({"price": [500_000.0], "low": [470_000.0], "high": [540_000.0]}))
    assert low == pytest.approx(470_000, rel=0.01) and high == pytest.approx(540_000, rel=0.01)


@pytest.mark.parametrize(("place", "flat_type", "floor", "message"), [
    ("NOWHERE (WHOLE TOWN)", "4 ROOM", 5, "no past sales in"),
    (STREET, "2 ROOM", 5, "no past 2 ROOM sales"),
    (STREET, "4 ROOM", 50, "between 1 and"),
])
def test_place_says_what_is_wrong(service, place, flat_type, floor, message):
    with pytest.raises(UnknownFlat, match=message):
        service.value(place, flat_type, floor)


def test_page_prices_a_street(service, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: service))
    page = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    page.selectbox[0].select(STREET).run()
    assert not page.exception
    assert any("for an exact block" in m.value for m in page.markdown)


def test_calculator_page(service, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: service))
    page = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    said = lambda text: any(text in m.value for m in page.markdown)  # noqa: E731
    assert not page.exception and said("to get your money back after 10 years") and not said("Is that likely")
    next(b for b in page.selectbox if b.key == "address calculator").select(STREET).run()
    assert not page.exception and said("Is that likely")
    for loan in ("Bank loan", "No loan"):
        next(b for b in page.selectbox if b.label == "How you pay").select(loan).run()
        assert not page.exception
    slide = lambda label, to: next(n for n in page.slider if n.label == label).set_value(to).run()  # noqa: E731
    before = next(m.value for m in page.markdown if "Sell for" in m.value)
    assert next(n for n in page.slider if n.label == "Loan interest rate").disabled  # no loan, no rate
    slide("Profit you want", 50_000)
    assert said("to make") and next(m.value for m in page.markdown if "Sell for" in m.value) != before
    slide("Years until you sell", 20)
    assert not page.exception and any("stops at 10 years" in i.value for i in page.info)
    pick = lambda label, to: next(b for b in page.selectbox if b.label == label).select(to).run()  # noqa: E731
    pick("How you pay", "HDB loan")
    assert not said("Your costs so far")
    pick("When did you buy it?", date.today().year - 12)
    assert not page.exception and said("Your costs so far") and said("if you sell now, 12 years after buying") and said("If you sold today")
    slide("Years from now until you sell", 3)
    assert not page.exception and said("if you sell in 3 years, 15 years after buying")
    pick("When did you buy it?", date.today().year - 2)  # 3 years of the minimum stay are left
    assert not page.exception and said("if you sell in 3 years, 5 years after buying") and not said("If you sold today")


def test_lease_narrows_a_street_to_blocks_of_that_age(service, finder):
    options = finder.options(STREET)["flat_types"]["4 ROOM"]
    assert list(options["leases"]) == [50, 60, 70, 80]  # leases started in 1981 to 2009, and it is Dec 2024
    everything = service.value(STREET, "4 ROOM", 5)["place"]
    parts = {lease: service.value(STREET, "4 ROOM", 5, lease_from=lease) for lease in options["leases"]}
    assert sum(v["place"]["blocks"] for v in parts.values()) == everything["blocks"]
    for lease, v in parts.items():
        assert lease <= v["flat"]["lease_years_left"] < lease + 10
        assert {s["address"] for s in v["past_sales"]} <= finder.blocks_in(STREET, lease)
    with pytest.raises(UnknownFlat, match="has 30 to 39 years"):
        service.value(STREET, "4 ROOM", 5, lease_from=30)


def test_page_offers_years_of_lease_left(service, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setattr(PriceService, "load", staticmethod(lambda: service))
    page = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    page.selectbox[0].select(STREET).run()
    lease = next(b for b in page.selectbox if b.label == "Years of lease left")
    lease.select(70).run()
    assert not page.exception and any("Leases left run from 7" in m.value for m in page.markdown)
    page.selectbox[0].select(f"3 {ROAD.upper().replace('NTH', 'NORTH').replace('AVE', 'AVENUE')}").run()
    fixed = next(t for t in page.text_input if t.label == "Years of lease left")
    assert not page.exception and fixed.disabled and fixed.value == "57"
