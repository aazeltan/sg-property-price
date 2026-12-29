import pytest
from pydantic import ValidationError

from sgprice.profit import BUYERS, GRID_RATES, GST, LOANS, Plan, by_year_and_rate, if_sold_for, instalment, outlook_at, repay, rule, so_far, stamp_duty, target

CITIZEN, PR, SECOND = BUYERS
FREE = {"loan": "No loan", "buying_agent": 0, "selling_agent": 0, "buying_fees": 0, "selling_fees": 0}


@pytest.mark.parametrize(("price", "duty"), [
    (180_000, 1_800), (360_000, 5_400), (600_000, 12_600), (1_000_000, 24_600), (1_500_000, 44_600), (3_500_000, 149_600), (500_033, 9_600)])
def test_stamp_duty_bands(price, duty):
    assert stamp_duty(price) == (duty, 0)


def test_extra_stamp_duty_depends_on_the_buyer():
    assert [stamp_duty(600_000, rule(BUYERS[b]))[1] for b in (CITIZEN, PR, SECOND)] == [0, 30_000, 120_000]


def test_a_past_purchase_uses_the_rules_of_its_year():
    assert [stamp_duty(1_200_000, year=y)[0] for y in (2010, 2017, 2018, 2022, 2023)] == [30_600, 30_600, 32_600, 32_600, 32_600]
    assert [stamp_duty(2_000_000, year=y)[0] for y in (2017, 2022, 2023)] == [54_600, 64_600, 69_600]
    assert [rule(BUYERS[SECOND], y) for y in (2012, 2013, 2018, 2019, 2021, 2022, 2023, None)] == [0, 0.07, 0.07, 0.12, 0.12, 0.17, 0.20, 0.20]
    assert [rule(BUYERS[PR], y) for y in (2012, 2013)] == [0, 0.05]
    assert [rule(GST, y) for y in (2002, 2003, 2006, 2007, 2023, 2026)] == [0.03, 0.04, 0.05, 0.07, 0.08, 0.09]


def test_costs_so_far_for_a_flat_already_bought():
    plan = Plan(price=400_000, bought=2016, held=10, years=12, buying_agent=0.01, renovation=30_000, monthly_costs=100)
    s = so_far(plan)
    paid, owed = repay(Plan(price=400_000, years=10))
    assert s["loan_left"] == pytest.approx(owed) and s["loan_repaid"] == pytest.approx(300_000 - owed)
    assert s["costs"] == {"Stamp duty": 6_600, "Your agent when buying": pytest.approx(4_280), "Legal and admin fees when buying": 1_800,
                          "Renovation": 30_000, "Loan interest": pytest.approx(sum(paid) - 300_000 + owed), "Running costs": 12_000}
    assert s["total"] == pytest.approx(sum(s["costs"].values()))
    assert s["instalment_now"] == pytest.approx(paid[0])  # same rate, so the same instalment
    # Selling today, the target covers the price, everything so far and the selling costs
    today = target(plan.model_copy(update={"years": 10}))
    assert today["money_back"] == pytest.approx(400_000 + s["total"] + today["costs"]["Your agent when selling"] + 500)
    assert s["cpf_refund"] == pytest.approx(today["cpf_refund"])


def test_a_new_rate_only_changes_the_years_ahead():
    plan = Plan(price=400_000, bought=2016, held=10, years=15, rate_ahead=0.05)
    assert so_far(plan)["costs"] == so_far(plan.model_copy(update={"rate_ahead": 0.01}))["costs"]
    paid, _ = repay(plan)
    assert paid[119] < paid[120] and len(paid) == 180
    rows = by_year_and_rate(plan)
    assert sorted({r["years"] for r in rows}) == [10, 11, 12, 13, 15, 17, 20, 25]
    now = [r["sale"] for r in rows if r["years"] == 10]
    assert max(now) - min(now) < 0.01  # selling today, future rates cannot matter


def test_past_purchase_limits():
    assert Plan(price=400_000, bought=2015, held=3, years=5, loan_share=0.9).loan_share == 0.9
    assert Plan(price=400_000, bought=2100).held == 0
    for bad in ({"loan_share": 0.9}, {"bought": 2016, "held": 10, "years": 8}, {"bought": 1995}):
        with pytest.raises(ValidationError):
            Plan(price=400_000, **bad)


def test_instalment_matches_the_textbook_formula():
    assert instalment(450_000, 0.026, 300) == pytest.approx(2041.5, abs=0.5)
    assert instalment(12_000, 0, 12) == 1000


def test_loan_is_fully_repaid_at_the_end_and_the_rate_can_change():
    for loan in ("HDB loan", "Bank loan"):
        paid, owed = repay(Plan(price=600_000, years=25, loan=loan))
        assert len(paid) == 300 and owed == pytest.approx(0, abs=0.01)
    assert paid[23] < paid[24]  # the bank rate goes from 2% to 3% after 2 years
    paid, owed = repay(Plan(price=600_000, years=20, loan_years=10))
    assert len(paid) == 120 and owed == pytest.approx(0, abs=0.01)


def test_with_no_fees_or_loan_you_only_need_price_plus_stamp_duty():
    t = target(Plan(price=600_000, years=5, **FREE))
    assert t["money_back"] == pytest.approx(612_600)
    assert t["beat_savings"] == pytest.approx(612_600 * 1.025**5)


@pytest.mark.parametrize("loan", list(LOANS))
def test_target_is_exactly_where_profit_is_zero(loan):
    plan = Plan(price=640_000, years=8, loan=loan, buyer=PR, renovation=40_000, monthly_costs=90)
    t = target(plan)
    assert if_sold_for(plan, t["money_back"])["profit"] == pytest.approx(0, abs=0.01)
    assert if_sold_for(plan, t["beat_savings"])["against_savings"] == pytest.approx(0, abs=0.01)
    assert t["beat_savings"] > t["money_back"] > plan.price
    # the listed costs explain the whole gap
    assert plan.price + sum(t["costs"].values()) == pytest.approx(t["money_back"])


def test_profit_wanted_is_what_is_left_after_all_costs():
    plan = Plan(price=600_000, profit=50_000)
    assert if_sold_for(plan, target(plan)["money_back"])["profit"] == pytest.approx(50_000)
    t = target(plan)  # the page lists these rows, so they must add up
    assert plan.price + sum(t["costs"].values()) + plan.profit == pytest.approx(t["money_back"])


def test_rent_saved_lowers_the_target_and_dearer_loans_raise_it():
    base = target(Plan(price=600_000))["money_back"]
    assert target(Plan(price=600_000, monthly_rent_saved=1_000))["money_back"] < base
    assert target(Plan(price=600_000, later_rate=0.045))["money_back"] > base


def test_sale_money_goes_to_the_lender_then_cpf_then_you():
    plan = Plan(price=600_000, years=10)
    s = if_sold_for(plan, 800_000)
    fees = 800_000 * 0.02 * 1.09 + plan.selling_fees
    assert s["loan_left"] + s["to_cpf"] + s["cash"] + fees == pytest.approx(800_000)
    low = if_sold_for(plan, 400_000)  # not enough to refund CPF in full
    assert low["to_cpf"] == pytest.approx(400_000 - low["loan_left"]) and low["cash"] < 0


def test_bank_buyers_pay_some_of_the_down_payment_in_cash():
    same = dict(price=600_000, years=5, first_rate=0.026, later_rate=0.026)
    gap = target(Plan(**same))["cpf_refund"] - target(Plan(**same, loan="Bank loan"))["cpf_refund"]
    assert gap == pytest.approx(30_000 * 1.025**5)


@pytest.mark.parametrize("bad", [{"years": 4}, {"loan_share": 0.8}, {"price": 0}, {"buyer": "Foreigner"}])
def test_rules_are_enforced(bad):
    with pytest.raises(ValidationError):
        Plan(**{"price": 600_000, **bad})


def test_outlook_between_horizons():
    value = {"price": {"low": 90.0, "price": 100.0, "high": 110.0},
             "outlook": [{"years": 5, "low": 80.0, "mid": 121.0, "high": 150.0}, {"years": 10, "low": 70.0, "mid": 144.0, "high": 200.0}]}
    assert outlook_at(value, 5)["mid"] == pytest.approx(121) and 121 < outlook_at(value, 7)["mid"] < 144
    assert outlook_at(value, 11) is None


@pytest.mark.parametrize("goal", ["money_back", "beat_savings"])
def test_grid_matches_single_answers_and_rises_with_the_rate(goal):
    plan = Plan(price=600_000, years=9, loan="Bank loan")
    grid = by_year_and_rate(plan, goal)
    cell = {(g["years"], g["rate"]): g["sale"] for g in grid}
    assert cell[9, None] == target(plan)[goal]
    assert cell[5, 0.04] == target(Plan(price=600_000, years=5, loan="Bank loan", first_rate=0.04, later_rate=0.04))[goal]
    for years in {g["years"] for g in grid}:
        row = [cell[years, r] for r in GRID_RATES]
        assert row == sorted(row)
    assert grid[0]["rise"] == pytest.approx(grid[0]["sale"] / 600_000 - 1)


def test_grid_without_a_loan_has_no_rates():
    assert {g["rate"] for g in by_year_and_rate(Plan(price=600_000, loan="No loan"))} == {None}
