"""What must a flat sell for, some years from now, to make a profit?

Two answers, because "profit" has two meanings:
- money back: the sale covers everything paid, including fees, stamp duty and loan interest;
- beat savings: it also covers what your own money would have earned if left in savings or CPF.

Rules and rates were checked on 26 Dec 2026; sources are in docs/how-it-works.md. They change, so
everything that is not a tax rule is an input with a default.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

CHECKED = "26 Dec 2026"
# Rules by the year they apply from. Only the year of purchase is asked, so each year uses the rule in force on 1 July.
FIRST_YEAR = 2000  # the HDB loan and CPF rates have been the same since 1999
_LOWER_BANDS = ((180_000, 0.01), (180_000, 0.02))
STAMP_DUTY = {  # (size of the band, rate)
    2000: (*_LOWER_BANDS, (math.inf, 0.03)),
    2018: (*_LOWER_BANDS, (640_000, 0.03), (math.inf, 0.04)),
    2023: (*_LOWER_BANDS, (640_000, 0.03), (500_000, 0.04), (1_500_000, 0.05), (math.inf, 0.06)),
}
# Additional Buyer's Stamp Duty. Foreigners are left out: they cannot buy a resale flat on their own.
BUYERS = {
    "Citizen, or married couple with a citizen: only home": {2000: 0.0},
    "Permanent residents: only home": {2000: 0.0, 2013: 0.05},
    "Citizen who already owns a home": {2000: 0.0, 2013: 0.07, 2019: 0.12, 2022: 0.17, 2023: 0.20},
}
GST = {2000: 0.03, 2003: 0.04, 2004: 0.05, 2007: 0.07, 2023: 0.08, 2024: 0.09}
MORTGAGE_DUTY, MORTGAGE_DUTY_CAP = 0.004, 500
CPF_RATE = 0.025
MIN_YEARS = 5  # minimum stay before a resale flat can be sold, so seller's stamp duty (4 years) never applies
MAX_LOAN = 0.75
MAX_LOAN_BEFORE = 0.90  # HDB loans went up to 90% until Dec 2021
BANK_MIN_CASH = 0.05
GRID_YEARS = (5, 6, 7, 8, 10, 12, 15, 20)
GRID_AHEAD = (0, 1, 2, 3, 5, 7, 10, 15)  # years from now, for a flat already bought
GRID_RATES = (0.015, 0.02, 0.03, 0.04, 0.05)  # bank loans were near 1.4% in 2026 and above 4% in 2023
INTRO_YEARS = 2  # bank packages usually fix the rate for about 2 years

# What each way of paying usually costs: yearly rate at first and later, legal and admin fees to buy and to sell
LOANS = {
    "HDB loan": {"first_rate": 0.026, "later_rate": 0.026, "buying_fees": 1_300, "selling_fees": 500},
    "Bank loan": {"first_rate": 0.020, "later_rate": 0.030, "buying_fees": 2_800, "selling_fees": 2_800},
    "No loan": {"first_rate": 0.0, "later_rate": 0.0, "buying_fees": 1_300, "selling_fees": 500},
}


def rule(by_year: dict, year: int | None = None):
    """The rule in force in a year, or the latest one."""
    return by_year[max(y for y in by_year if year is None or y <= year)]


class Plan(BaseModel):
    """Everything the sum needs. Rates and shares are fractions: 0.026 is 2.6%.

    For a flat already bought, set `bought`. `years` still counts from the purchase, `first_rate` and
    `later_rate` are what the loan has cost so far, and `rate_ahead` applies from now on.
    """
    price: float = Field(ge=50_000, le=5_000_000, examples=[600_000])
    years: int = Field(10, ge=MIN_YEARS, le=80, description="Years from buying to selling")
    bought: int | None = Field(None, ge=FIRST_YEAR, le=2100, description="Year of purchase, if already bought")
    held: int | None = Field(None, ge=0, le=60, description="Years since the purchase. Default: worked out from `bought`")
    loan: Literal["HDB loan", "Bank loan", "No loan"] = "HDB loan"
    loan_share: float = Field(MAX_LOAN, ge=0, le=MAX_LOAN_BEFORE)
    loan_years: int = Field(25, ge=5, le=30)
    first_rate: float | None = Field(None, ge=0, le=0.15, description=f"Loan rate for the first {INTRO_YEARS} years")
    later_rate: float | None = Field(None, ge=0, le=0.15)
    rate_ahead: float | None = Field(None, ge=0, le=0.15, description="Loan rate from now on, if already bought. Default: later_rate")
    buyer: Literal[tuple(BUYERS)] = next(iter(BUYERS))
    buying_agent: float = Field(0.01, ge=0, le=0.05, description="Before GST")
    selling_agent: float = Field(0.02, ge=0, le=0.05, description="Before GST")
    buying_fees: float | None = Field(None, ge=0, le=100_000)
    selling_fees: float | None = Field(None, ge=0, le=100_000)
    renovation: float = Field(0, ge=0, le=1_000_000)
    monthly_costs: float = Field(0, ge=0, le=20_000, description="Town council, property tax, upkeep")
    monthly_rent_saved: float = Field(0, ge=0, le=20_000, description="Rent you would pay if you did not buy")
    savings_rate: float = Field(CPF_RATE, ge=0, le=0.15)
    profit: float = Field(0, ge=0, le=5_000_000, description="Profit wanted on top")
    cpf_share: float = Field(1, ge=0, le=1, description="Share of the down payment and instalments paid from CPF")

    def model_post_init(self, _: object) -> None:
        for name, usual in LOANS[self.loan].items():
            if getattr(self, name) is None:
                setattr(self, name, usual)
        if self.loan == "No loan":
            self.loan_share = 0
        if self.held is None:
            self.held = max(0, date.today().year - self.bought) if self.bought else 0
        if self.rate_ahead is None:
            self.rate_ahead = self.later_rate
        if self.years < self.held:
            raise ValueError("years must be at least the years since you bought")
        if self.loan_share > MAX_LOAN and not self.bought:
            raise ValueError(f"loan_share is at most {MAX_LOAN} for a new purchase")


def stamp_duty(price: float, extra: float = 0, year: int | None = None) -> tuple[int, int]:
    """Buyer's Stamp Duty and the additional duty, each rounded down to the dollar."""
    duty, left = 0.0, price
    for size, rate in rule(STAMP_DUTY, year):
        duty += min(left, size) * rate
        left = max(0, left - size)
    return math.floor(round(duty, 6)), math.floor(round(price * extra, 6))


def instalment(balance: float, rate: float, months: int) -> float:
    r = rate / 12
    return balance / months if r == 0 else balance * r / (1 - (1 + r) ** -months)


def repay(plan: Plan) -> tuple[list[float], float]:
    """Each monthly instalment until the sale, and what is still owed then."""
    balance, months = plan.price * plan.loan_share, plan.loan_years * 12
    paid = []
    for month in range(min(plan.years * 12, months)):
        if month in (0, INTRO_YEARS * 12, plan.held * 12):  # the only months when the rate can change
            ahead = plan.held and month >= plan.held * 12
            rate = plan.rate_ahead if ahead else plan.first_rate if month < INTRO_YEARS * 12 else plan.later_rate
            amount = instalment(balance, rate, months - month)
        balance += balance * rate / 12 - amount
        paid.append(amount)
    return paid, max(0.0, balance)


def grow(first: float, monthly: list[float], rate: float, years: int) -> float:
    """Value at the sale of money paid at the start and at the end of each month."""
    end = years * 12
    return first * (1 + rate) ** years + sum(x * (1 + rate) ** ((end - m) / 12) for m, x in enumerate(monthly, 1))


def buying_costs(plan: Plan) -> dict[str, float]:
    duty, extra_duty = stamp_duty(plan.price, rule(BUYERS[plan.buyer], plan.bought), plan.bought)
    return {
        "Stamp duty": duty, "Additional stamp duty": extra_duty,
        "Your agent when buying": plan.price * plan.buying_agent * (1 + rule(GST, plan.bought)),
        "Legal and admin fees when buying": plan.buying_fees + min(MORTGAGE_DUTY_CAP, plan.price * plan.loan_share * MORTGAGE_DUTY),
        "Renovation": plan.renovation,
    }


def cpf_refund(plan: Plan, instalments: list[float], years: int) -> float:
    """CPF used, with interest, which goes back to your CPF account at the sale."""
    down = plan.price * (1 - plan.loan_share)
    cash_first = plan.price * BANK_MIN_CASH if plan.loan == "Bank loan" else 0  # banks want part of the down payment in cash
    return grow(min(down * plan.cpf_share, max(0, down - cash_first)), [x * plan.cpf_share for x in instalments], CPF_RATE, years)


def so_far(plan: Plan) -> dict:
    """What a flat bought in the past has cost up to today, and what is left to pay."""
    paid, owed = repay(plan.model_copy(update={"years": plan.held}))
    months, borrowed = plan.held * 12, plan.price * plan.loan_share
    next_year = repay(plan.model_copy(update={"years": plan.held + 1}))[0][months:]
    costs = {**buying_costs(plan), "Loan interest": sum(paid) + owed - borrowed, "Running costs": plan.monthly_costs * months,
             "Rent saved": -plan.monthly_rent_saved * months}
    return {"costs": {k: v for k, v in costs.items() if v}, "total": sum(costs.values()), "loan_left": owed, "loan_repaid": borrowed - owed,
            "instalment_now": next_year[0] if next_year else 0.0,
            "cpf_refund": cpf_refund(plan, paid + [0] * (months - len(paid)), plan.held)}


def target(plan: Plan) -> dict:
    """The sale prices that give your money back, and that beat savings, with the costs behind them."""
    borrowed = plan.price * plan.loan_share
    buying = buying_costs(plan)
    paid, owed = repay(plan)
    interest = sum(paid) + owed - borrowed
    months = plan.years * 12
    living = plan.monthly_costs - plan.monthly_rent_saved
    instalments = paid + [0.0] * (months - len(paid))
    monthly = [x + living for x in instalments]
    upfront = plan.price - borrowed + sum(buying.values())
    kept = 1 - plan.selling_agent * (1 + rule(GST))  # share of the sale price left after the agent

    def sell_for(own_money: float) -> float:
        return max(0.0, (own_money + owed + plan.selling_fees + plan.profit) / kept)

    own = grow(upfront, monthly, 0, plan.years)
    own_with_savings = grow(upfront, monthly, plan.savings_rate, plan.years)
    money_back, beat_savings = sell_for(own), sell_for(own_with_savings)
    costs = {**buying, "Loan interest": interest, "Running costs": plan.monthly_costs * months,
             "Rent saved": -plan.monthly_rent_saved * months,
             "Your agent when selling": money_back * plan.selling_agent * (1 + rule(GST)), "Legal and admin fees when selling": plan.selling_fees}
    return {
        "money_back": money_back, "beat_savings": beat_savings,
        "yearly_growth_money_back": yearly(money_back, plan), "yearly_growth_beat_savings": yearly(beat_savings, plan),
        "costs": {k: v for k, v in costs.items() if v}, "first_instalment": paid[0] if paid else 0.0,
        "later_instalment": paid[INTRO_YEARS * 12] if len(paid) > INTRO_YEARS * 12 else 0.0,
        "upfront": upfront, "loan_left": owed, "cpf_refund": cpf_refund(plan, instalments, plan.years), "own_money": own, "own_money_with_savings": own_with_savings,
    }


def by_year_and_rate(plan: Plan, goal: str = "money_back") -> list[dict]:
    """The target sale price for each selling year and loan rate. `rate` None means the plan's own rates.

    `goal` is "money_back" or "beat_savings". Everything else in the plan stays the same. For a flat
    already bought, the rows start from now and a new rate only applies from now on.
    """
    rows = GRID_YEARS if not plan.held else [plan.held + y for y in GRID_AHEAD if plan.held + y >= MIN_YEARS]
    out = []
    for years in sorted({*rows, plan.years}):
        for rate in (None, *GRID_RATES) if plan.loan_share else (None,):
            rates = {} if rate is None else {"rate_ahead": rate} if plan.held else {"first_rate": rate, "later_rate": rate}
            sale = target(plan.model_copy(update={"years": years, **rates}))[goal]
            out.append({"years": years, "rate": rate, "sale": sale, "rise": sale / plan.price - 1})
    return out


def yearly(sale: float, plan: Plan) -> float:
    return (sale / plan.price) ** (1 / plan.years) - 1


def if_sold_for(plan: Plan, sale: float) -> dict:
    """Profit at a given sale price, and how the money is split between the lender, CPF and cash."""
    t = target(plan)
    after_costs = sale * (1 - plan.selling_agent * (1 + rule(GST))) - plan.selling_fees
    after_loan = sale - t["loan_left"]
    # Sold at market value, CPF takes no more than what the loan leaves, and no cash top-up is needed
    refund = min(t["cpf_refund"], max(0.0, after_loan))
    return {
        "sale": sale, "profit": after_costs - t["loan_left"] - t["own_money"],
        "against_savings": after_costs - t["loan_left"] - t["own_money_with_savings"],
        "loan_left": t["loan_left"], "to_cpf": refund, "cash": after_costs - t["loan_left"] - refund,
    }


def outlook_at(value: dict, years: int) -> dict | None:
    """The outlook (`value` from PriceService.value) in between its horizons, or None beyond the last one."""
    points = [{"years": 0, "low": value["price"]["low"], "mid": value["price"]["price"], "high": value["price"]["high"]}, *value["outlook"]]
    for a, b in zip(points, points[1:]):
        if a["years"] <= years <= b["years"]:
            w = (years - a["years"]) / (b["years"] - a["years"])
            return {k: a[k] ** (1 - w) * b[k] ** w for k in ("low", "mid", "high")}
    return None
