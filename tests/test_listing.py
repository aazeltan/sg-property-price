import sys
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from sgprice.flats import FlatFinder
from sgprice.listing import CONTACTS, Listing, ReadFailed, area_in_sqm, check, match_address, read_with_claude, read_with_rules

sys.path.insert(0, str(Path(__file__).parents[1] / "evals"))
from run_listings import grade, load_cases, summarise  # noqa: E402

BLANK = dict(kind="hdb for sale", block=None, street=None, town=None, flat_type=None, floor=None, floor_level=None,
             area=None, area_unit=None, asking_price=None, highlights=[])


def listing(**said) -> Listing:
    return Listing(**BLANK | said)


@pytest.fixture(scope="module")
def finder(sales, buildings):
    return FlatFinder(sales, buildings)


class FakeClaude:
    """Stands in for the API: tests must not cost money or need a key."""

    def __init__(self, answer=None, stop_reason="end_turn", error=None):
        self.answer, self.stop_reason, self.error, self.sent = answer, stop_reason, error, None
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **request):
        self.sent = request
        if self.error:
            raise self.error
        return SimpleNamespace(parsed_output=self.answer, stop_reason=self.stop_reason,
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=200))


def test_complete_listing_needs_no_questions(finder):
    draft = check(listing(block="Blk 3", street="Bedok Nth Ave 1", flat_type="4 ROOM", floor=5, area=969, area_unit="sqft",
                          asking_price=500_000), finder)
    assert (draft.address, draft.flat_type, draft.floor, draft.area_sqm) == ("3 BEDOK NORTH AVENUE 1", "4 ROOM", 5, 90.0)
    assert draft.questions == []


def test_nothing_said_means_everything_is_asked(finder):
    draft = check(listing(), finder)
    assert draft.address is None and draft.floor is None and draft.area_sqm is None
    assert len(draft.questions) == 4


def test_vague_floor_is_estimated_and_asked(finder):
    draft = check(listing(block="3", street="Bedok North Avenue 1", flat_type="4 ROOM", floor_level="high", area=90), finder)
    assert draft.floor == 10  # of 12
    assert len(draft.questions) == 1 and "high floor" in draft.questions[0]


@pytest.mark.parametrize(("said", "blank", "question"), [
    (dict(flat_type="5 ROOM"), "flat_type", "only has 4 room"),
    (dict(floor=40), "floor", "has 12 floors"),
    (dict(area=9, area_unit="sqm"), "area_sqm", "looks wrong"),
])
def test_impossible_facts_are_asked_not_used(finder, said, blank, question):
    fine = dict(block="3", street="Bedok North Avenue 1", flat_type="4 ROOM", floor=5, area=90, area_unit="sqm")
    draft = check(listing(**fine | said), finder)
    assert getattr(draft, blank) is None
    assert len(draft.questions) == 1 and question in draft.questions[0]


def test_unclear_block_offers_choices_and_never_guesses(finder):
    draft = check(listing(block="3", town="Bedok"), finder)
    assert draft.address is None and "3 BEDOK NORTH AVENUE 1" in draft.similar_addresses
    assert check(listing(block="3", street="Bedok North Avenu 1"), finder).similar_addresses == ["3 BEDOK NORTH AVENUE 1"]
    assert check(listing(block="999", street="Bedok North Avenue 1"), finder).similar_addresses == []
    assert check(listing(block="3", street="Bedok North Avenue 2"), finder).address is None
    assert "3A BEDOK NORTH AVENUE 1" in match_address(listing(block="3", street="Bedok North Ave 1"), ["3A BEDOK NORTH AVENUE 1"])[1]
    chosen = check(listing(block="3", town="Bedok", flat_type="4 ROOM", floor=5, area=90), finder, "3 BEDOK NORTH AVENUE 1")
    assert chosen.address == "3 BEDOK NORTH AVENUE 1" and chosen.questions == []


def test_rent_is_not_compared_with_a_sale_price(finder):
    draft = check(listing(kind="something else", asking_price=2600), finder)
    assert draft.asking_price is None and "does not look like" in draft.questions[0]


def test_size_units():
    assert area_in_sqm(listing(area=1000, area_unit="sqft")) == 92.9
    assert area_in_sqm(listing(area=1000)) == 92.9  # no unit, but no HDB flat is 1000 sqm
    assert area_in_sqm(listing(area=95)) == 95


def test_claude_reader_sends_text_without_contacts():
    client = FakeClaude(listing(block="3"))
    got, _ = read_with_claude("Blk 3, $838,888. Call Jo 9123 4567 or +65 81234567, jo@x.com. S(560535)", client)
    sent = client.sent["messages"][0]["content"]
    assert got.block == "3"
    assert "9123" not in sent and "8123" not in sent and "jo@" not in sent
    assert "$838,888" in sent and "560535" in sent


def test_contacts_pattern_leaves_the_flat_alone():
    text = "#08-1234 98 sqm 1,055 sqft $1,050,000 Blk 998A 2 to 4"
    assert CONTACTS.sub("", text) == text


@pytest.mark.parametrize("client", [
    FakeClaude(stop_reason="refusal"),
    FakeClaude(listing(), stop_reason="schema_enforcement_failed"),
    FakeClaude(error=ValueError("cut-off JSON")),
    FakeClaude(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))),
])
def test_unusable_answers_become_one_error(client):
    with pytest.raises(ReadFailed):
        read_with_claude("text", client)


def test_rules_read_a_tidy_listing():
    got = read_with_rules("Blk 3 Bedok North Avenue 1, 4 Room, 90 sqm, #05-12, renovated, $628k")
    assert (got.block, got.flat_type, got.floor, got.area, got.asking_price) == ("3", "4 ROOM", 5, 90, 628_000)
    assert got.highlights == ["renovated"]


def test_every_eval_answer_can_be_scored():
    cases = load_cases()
    assert len({c["id"] for c in cases}) == len(cases) >= 50
    rows = []
    for c in cases:
        e = c["expected"]
        perfect = Listing(**BLANK | e, ) if e["area"] is None else Listing(**BLANK | e | {"area_unit": "sqm"})
        rows.append(c | {"grades": grade(perfect, e)})
    assert summarise(rows)["all_fields_right_pct"] == 100
    rows = [c | {"grades": grade(listing(), c["expected"])} for c in cases]
    assert summarise(rows)["ready_to_price_pct"] < 15  # saying nothing must not score well


@pytest.mark.parametrize(("text", "field", "value"), [
    ("4rm at 684B CCK Crescent", "street", "CHOA CHU KANG CRESCENT"), ("3 bedroom HDB in Simei", "flat_type", "4 ROOM"),
    ("3 bedroom condo", "flat_type", None), ("Blk 1 Yishun St 11, 4NG", "flat_type", "4 ROOM"), ("Blk 4A Boon Tiong Rd", "flat_type", None),
    ("13/F", "floor", 13), ("Level: 7 to 9", "floor", 8), ("asking 560k", "asking_price", 560_000), ("bought at 380k", "asking_price", None),
    ("Ask 838,888", "asking_price", 838_888), ("asking about 400 sqm", "asking_price", None),
])
def test_rules_read_casual_wording(text, field, value):
    assert getattr(read_with_rules(text), field) == value
