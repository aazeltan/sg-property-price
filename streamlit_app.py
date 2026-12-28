"""The web page:

    streamlit run streamlit_app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.listing import MAX_CHARS, connect  # noqa: E402
from sgprice.profit import BUYERS, CHECKED, INTRO_YEARS, LOANS, MAX_LOAN, MIN_YEARS, Plan, by_year_and_rate, if_sold_for, outlook_at, target  # noqa: E402
from sgprice.service import MODEL_PATH, PriceService, UnknownFlat, track_record  # noqa: E402

MAP_DIR = Path("data/processed/price_map")
BLUE, RED, GREY = "#257de0", "#ec4647", "#8a8984"  # readable on light and dark

st.set_page_config(page_title="HDB resale prices", page_icon=":material/home_work:", layout="wide")


# Average error on 300 sales from Oct to Dec 2025 that the model had not seen
PLACE_ERROR_PCT = {"street": 5, "town": 9}


def version() -> tuple:
    """Changes whenever the code, model, map or scores do. The host updates files while the app
    runs, and without this Streamlit would keep using the old model and code from memory."""
    files = [MODEL_PATH, *MAP_DIR.glob("*"), *Path("reports").glob("*.json"), *Path(__file__).parent.glob("src/sgprice/**/*.py")]
    return tuple(sorted((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files if f.exists()))


# Only the latest copy is kept: two would not fit in the free host's memory
@st.cache_resource(show_spinner="Loading the model", max_entries=1)
def _service(version: tuple) -> PriceService:
    return PriceService.load()


def load_service() -> PriceService:
    return _service(version())


@st.cache_data(max_entries=1)
def _addresses(version: tuple) -> list[str]:
    finder = _service(version).finder
    return finder.places() + finder.addresses()


def load_addresses() -> list[str]:
    return _addresses(version())


@st.cache_data(max_entries=1)
def _map(version: tuple) -> str:
    page = (MAP_DIR / "index.html").read_text()
    data = (MAP_DIR / "data.js").read_text()
    return page.replace('<script src="data.js"></script>', f"<script>{data}</script>")


def load_map() -> str:
    return _map(version())


def md(text: str) -> str:
    """Streamlit reads $...$ as maths, so dollar signs need escaping."""
    return text.replace("$", r"\$")


def rounded(x: float) -> str:
    """Nearest thousand: more digits would suggest precision we do not have."""
    return f"${x / 1e6:.2f}m" if x >= 999_500 else f"${x / 1000:.0f}k"


def signed(x: float) -> str:
    return ("+" if x >= 0 else "−\u2060") + rounded(abs(x))


def pick_flat(service: PriceService, tab: str, draft: dict | None = None, label: str = "Block, street or town") -> tuple | None:
    """The form. `draft` pre-fills it from a pasted listing. `tab` keeps the two forms apart."""
    address = st.selectbox(
        label, load_addresses(), index=None, placeholder="Type a block, a street or a town",
        format_func=str.title, key=f"address {tab}",
    )
    if not address:
        return None
    draft = draft or {}
    options = service.finder.options(address)
    types, top = list(options["flat_types"]), options["max_floor"]
    suffix = f"{address} {tab} {st.session_state.get('reads', 0)}"

    def start(name: str, value: object) -> str:
        """The widget's key, with its first value set. Later edits by the user are kept."""
        key = f"{name} {suffix}"
        st.session_state.setdefault(key, value)
        return key

    a, b, c = st.columns(3)
    first = draft.get("flat_type") or ("4 ROOM" if "4 ROOM" in types else types[0])
    flat_type = a.selectbox("Flat type", types, format_func=str.capitalize, key=start("type", first))
    floor = b.number_input(f"Floor (1 to {top})", 1, top, key=start("floor", draft.get("floor") or options["middle_floor"]))
    median = options["flat_types"][flat_type]["median_area"]
    area = c.number_input("Size in sqm", 20, 400, key=start(f"area {flat_type}", round(draft.get("area_sqm") or median)),
                          help=f"The median {flat_type.lower()} here is {median:.0f} sqm")
    return address, flat_type, floor, area


def read_text() -> None:
    """Runs when the button is pressed, before the page is drawn, so it can set the block below."""
    text = st.session_state["text"].strip()
    if not text:
        return
    found = load_service().read_listing(text)
    st.session_state["found"] = found
    st.session_state["reads"] = st.session_state.get("reads", 0) + 1  # new keys, so old floor and size do not stick
    choose(found["draft"]["address"])


def choose(address: str | None) -> None:
    st.session_state["address listing"] = address


def current_draft() -> dict | None:
    """What the pasted text says about the block now chosen, or None if it is about another block."""
    found, address = st.session_state.get("found"), st.session_state.get("address listing")
    if not found or found["draft"]["address"] not in (None, address):
        return None
    return load_service().check_listing(found["listing"], address) if address else found["draft"]


def show_questions(draft: dict) -> None:
    if draft["questions"]:
        st.info(md("**Please check**\n\n" + "\n".join(f"- {q}" for q in draft["questions"])), icon=":material/help:")
    else:
        st.success("Everything needed was in the text. Check it below.", icon=":material/check:")
    for address in draft["similar_addresses"]:
        st.button(address.title(), on_click=choose, args=(address,))


def listing_page() -> None:
    st.text_area("Paste a listing or describe a flat", key="text", height=140, max_chars=MAX_CHARS,
                 placeholder="For example: 4rm at 684B CCK Crescent, 7th floor, 90 sqm, newly renovated, asking $520k")
    st.button("Read it", type="primary", on_click=read_text)
    st.caption("The text is sent to Claude, an AI model by Anthropic, to be read. Phone numbers and emails are removed first."
               if connect() else "The AI reader is off, so a simpler one is used. Tidy listings work best.")
    if "found" not in st.session_state:
        return
    draft = current_draft()
    if draft:
        show_questions(draft)
    picked = pick_flat(load_service(), "listing", draft)
    if picked:
        show_value(load_service().value(*picked), "listing", draft)


def show_asking(draft: dict, price: dict) -> None:
    """The asking price against the estimate, and what the listing claims that the model cannot see."""
    if draft["asking_price"]:
        a = PriceService.compare_asking(draft["asking_price"], price)
        where = {"above": "above the likely range", "below": "below the likely range", "inside": "inside the likely range"}
        side = "above" if a["gap"] >= 0 else "below"
        st.markdown(md(f"**Asking {rounded(a['asking_price'])}:** {abs(a['gap_pct']):.0f}% {side} the estimate, "
                       f"{where[a['against_range']]}."))
    if draft["highlights"]:
        st.caption(f"The text also mentions: {', '.join(draft['highlights'])}. The estimate cannot see this.")


def timeline(v: dict) -> alt.LayerChart:
    """Past sales in the block, then the outlook opening up from today."""
    today = pd.Timestamp(v["market_month"])
    past = pd.DataFrame(v["past_sales"], columns=["month", "address", "floors", "area", "price"])
    past["month"] = pd.to_datetime(past["month"])
    p = v["price"]
    fan = pd.DataFrame(
        [{"month": today, "low": p["low"], "mid": p["price"], "high": p["high"]}]
        + [{"month": today + pd.DateOffset(years=o["years"]), **{k: o[k] for k in ("low", "mid", "high")}} for o in v["outlook"]]
    )
    x = alt.X("month:T", title=None, axis=alt.Axis(format="%Y", grid=False, tickCount="year", labelOverlap=True))
    y = alt.Y("low:Q", title=None, axis=alt.Axis(format="$~s", tickCount=5), scale=alt.Scale(zero=False))
    tip = [alt.Tooltip("month:T", format="%b %Y", title="Date"), alt.Tooltip("high:Q", format="$,.0f", title="Strong"),
           alt.Tooltip("mid:Q", format="$,.0f", title="Middle"), alt.Tooltip("low:Q", format="$,.0f", title="Weak")]
    base = alt.Chart(fan)
    ends = base.transform_filter(alt.datum.month == alt.expr.toDate(fan["month"].iloc[-1].isoformat()))
    label = dict(align="left", dx=8, fontSize=13, color=GREY)
    return alt.layer(
        base.mark_area(color=BLUE, opacity=0.18).encode(x=x, y=y, y2="high:Q"),
        base.mark_line(color=BLUE, strokeWidth=2, strokeDash=[5, 4]).encode(x=x, y="mid:Q"),
        alt.Chart(past).mark_circle(color=GREY, size=60, opacity=0.65).encode(
            x=x, y="price:Q", tooltip=[
                alt.Tooltip("month:T", format="%b %Y", title="Sold"), alt.Tooltip("price:Q", format="$,.0f", title="Price"),
                alt.Tooltip("address:N", title="Block"), alt.Tooltip("floors:N", title="Floors"), alt.Tooltip("area:Q", format=".0f", title="Sqm")]),
        base.mark_circle(color=BLUE, size=90, opacity=1).encode(x=x, y="mid:Q", tooltip=tip),
        ends.mark_text(text="Strong", **label).encode(x=x, y="high:Q"),
        ends.mark_text(text="Middle", **label).encode(x=x, y="mid:Q"),
        ends.mark_text(text="Weak", **label).encode(x=x, y="low:Q"),
    ).properties(height=340, padding={"right": 50})


def reasons_chart(v: dict) -> alt.LayerChart:
    data = pd.DataFrame(v["reasons"].items(), columns=["reason", "effect"])
    data["label"] = data["effect"].map(signed)
    data["up"] = data["effect"] >= 0
    # Leave space for labels, but no empty half when everything points the same way
    low, high = min(data["effect"].min(), 0), max(data["effect"].max(), 0)
    room = 0.32 * ((high - low) or 1)
    x = alt.X("effect:Q", title=None, axis=None,
              scale=alt.Scale(domain=[low - room if low else 0, high + room if high else 0], nice=False))
    base = alt.Chart(data).encode(
        x=x, y=alt.Y("reason:N", sort=None, title=None, axis=alt.Axis(ticks=False, domain=False, labelFontSize=14, labelLimit=200)),
        tooltip=[alt.Tooltip("reason:N", title="Reason"), alt.Tooltip("effect:Q", format="+$,.0f", title="Effect")],
    )
    bars = base.mark_bar(size=16, cornerRadius=3).encode(color=alt.condition("datum.up", alt.value(BLUE), alt.value(RED)))
    text = dict(fontSize=14, color=GREY)
    return alt.layer(
        bars, base.transform_filter("datum.up").mark_text(align="left", dx=6, **text).encode(text="label:N"),
        base.transform_filter("!datum.up").mark_text(align="right", dx=-6, **text).encode(text="label:N"),
    ).properties(height=36 * len(data) + 10)


def show_what_if(v: dict, tab: str) -> None:
    """Policy scenarios: past periods replayed, and a discount for Plus or Prime rules."""
    st.markdown("#### What if policies change?")
    st.markdown("These are not forecasts. Each one asks: what if the next 5 years go like a past period, "
                "then growth returns to the main outlook?")
    last = v["outlook"][-1]
    columns = [f"In {o['years']} years" for o in v["outlook"]] + [f"In {last['years']} years, today's money"]
    rows = {"Main outlook, middle": [*(o["mid"] for o in v["outlook"]), last["real_mid"]]}
    for s in v["what_if"]:
        rows[f"{s['name']} ({s['period']})"] = [*(p["price"] for p in s["prices"]), s["prices"][-1]["real_price"]]
    st.table(pd.DataFrame.from_dict(rows, orient="index", columns=columns).map(lambda x: md(rounded(x))))
    with st.expander("What happened in those periods"):
        for s in v["what_if"]:
            st.markdown(f"**{s['name']}, {s['period']}:** {s['story']} "
                        f"Prices {'rose' if s['past_real_growth_pct'] >= 0 else 'fell'} "
                        f"{abs(s['past_real_growth_pct'])}% after inflation.")
        st.caption("Policies were never the only cause, so this shows what the market did, not what a policy did.")
    if st.toggle("Suppose this flat had Plus or Prime rules", key=f"plus {tab}"):
        cut = st.slider("Price discount you expect", 0, 40, 10, format="%d%%", key=f"plus discount {tab}")
        st.markdown(md(f"In {last['years']} years, the middle outlook would be **{rounded(last['mid'] * (1 - cut / 100))}** "
                       f"instead of {rounded(last['mid'])}."))
        st.caption("The discount is your guess. No Plus or Prime flat has reached the end of its 10-year minimum stay, so there "
                   "are no resales to measure. The rules: fewer buyers qualify because of an income limit, the whole flat "
                   "cannot be rented out, and the first owner pays HDB back part of the sale price.")


def show_value(v: dict, tab: str, draft: dict | None = None) -> None:
    f, p, place = v["flat"], v["price"], v["place"]
    for warning in v["warnings"]:
        st.warning(warning, icon=":material/info:")
    st.markdown(f"### {md(rounded(p['price']))} today")
    likely = f"Likely between **{rounded(p['low'])}** and **{rounded(p['high'])}** at {v['market_month']} prices. "
    if place:
        youngest, oldest = max(place["lease_years_left"]), min(place["lease_years_left"])
        blocks = f"the {place['blocks']} blocks" if place["blocks"] > 1 else "the 1 block"
        st.markdown(md(f"{likely}This is the median of {blocks} here with this flat type and floor. "
                       f"Leases left run from {oldest} to {youngest} years. "
                       f"Estimates like this were off by about {PLACE_ERROR_PCT[place['kind']]}% on average in tests, "
                       "against 3 to 4% for an exact block."))
    else:
        st.markdown(md(f"{likely}{f['lease_years_left']:.0f} years of lease left, {f['mrt_km']:.1f} km from "
                       f"{f['nearest_mrt'].title()} MRT."))
    if draft:
        show_asking(draft, p)

    st.markdown("#### Why this price")
    st.markdown(md(f"Starting from the average flat sold ({rounded(v['average_flat'])}), these push the price up or down."))
    st.altair_chart(reasons_chart(v), width="stretch")

    st.markdown("#### What it might be worth later")
    st.markdown("Trust the shaded range more than the middle line. Nobody can predict the market 5 or 10 years out.")
    st.altair_chart(timeline(v), width="stretch")
    where = "here" if place else "in this block"
    st.caption(f"Grey dots: {f['flat_type'].lower()} flats sold {where} since 2017 (up to 300 shown). Any floor and size."
               if v["past_sales"] else f"No past sales {where} to show.")
    rows = []
    for o in v["outlook"]:
        rows += [
            {"": f"In {o['years']} years", "Weak": rounded(o["low"]), "Middle": rounded(o["mid"]), "Strong": rounded(o["high"])},
            {"": "in today's money", "Weak": rounded(o["real_low"]), "Middle": rounded(o["real_mid"]),
             "Strong": rounded(o["real_high"])},
        ]
    st.table(pd.DataFrame(rows).set_index("").map(md))
    for o in v["outlook"]:
        st.markdown(md(f"**{o['years']} year middle:** inflation {signed(o['inflation_effect'])}, market growing faster than "
                       f"inflation {signed(o['market_effect'])}, lease down to {o['lease_then']} years {signed(o['ageing_effect'])}."))

    show_what_if(v, tab)

    if v["past_sales"]:
        with st.expander(f"Past sales {where}"):
            table = pd.DataFrame(v["past_sales"][:20])
            table["address"] = table["address"].str.title()
            table = table if place else table.drop(columns="address")
            table["price"] = table["price"].map("${:,}".format)
            st.dataframe(table.rename(columns={"month": "Month", "address": "Block", "floors": "Floors", "area": "Sqm", "price": "Price"}),
                         hide_index=True, width="stretch")


def ask_plan(value: dict | None) -> Plan:
    """The calculator's questions. Everything but the first three has a usual answer filled in."""
    a, b, c = st.columns(3)
    # A new key per flat, so choosing a flat fills in its estimate
    flat = "" if value is None else "{address} {flat_type} {floor} {area_sqm}".format(**value["flat"])
    start = 600_000 if value is None else round(value["price"]["price"], -3)
    price = a.number_input("You buy for ($)", 50_000, 5_000_000, start, step=5_000, key=f"buy price {flat}")
    years = b.number_input("You sell after (years)", MIN_YEARS, 30, 10, help="Resale flats have a 5-year minimum stay, so 5 is the earliest.")
    loan = c.selectbox("How you pay", list(LOANS))
    usual, answers = LOANS[loan], {}
    with st.expander("Loan, fees and other details"):
        buyer = st.selectbox("Who is buying", list(BUYERS), help="Decides the additional stamp duty: 0%, 5% or 20%.")
        if loan != "No loan":
            a, b, c, d = st.columns(4)
            answers["loan_share"] = a.number_input("Loan, % of price", 0, round(MAX_LOAN * 100), 75, step=5) / 100
            answers["loan_years"] = b.number_input("Loan length (years)", 5, 25 if loan == "HDB loan" else 30, 25, key=f"length {loan}")
            rate = dict(min_value=0.0, max_value=15.0, step=0.1, format="%.2f")
            answers["first_rate"] = c.number_input(f"Rate, first {INTRO_YEARS} years (%)", value=usual["first_rate"] * 100, key=f"first {loan}", **rate) / 100
            answers["later_rate"] = d.number_input("Rate after that (%)", value=usual["later_rate"] * 100, key=f"later {loan}", **rate) / 100
        a, b, c, d = st.columns(4)
        answers["buying_agent"] = a.number_input("Your agent when buying (%)", 0.0, 5.0, 1.0, step=0.5, help="9% GST is added.") / 100
        answers["selling_agent"] = b.number_input("Your agent when selling (%)", 0.0, 5.0, 2.0, step=0.5, help="9% GST is added.") / 100
        answers["buying_fees"] = c.number_input("Legal and admin, buying ($)", 0, 100_000, usual["buying_fees"], step=100, key=f"buying fees {loan}")
        answers["selling_fees"] = d.number_input("Legal and admin, selling ($)", 0, 100_000, usual["selling_fees"], step=100, key=f"selling fees {loan}")
        a, b, c = st.columns(3)
        answers["renovation"] = a.number_input("Renovation ($)", 0, 1_000_000, 0, step=5_000)
        answers["monthly_costs"] = b.number_input("Running costs a month ($)", 0, 20_000, 0, step=10, help="Town council charges, property tax, repairs.")
        answers["monthly_rent_saved"] = c.number_input("Rent you save a month ($)", 0, 20_000, 0, step=100,
                                                      help="What you would pay to rent if you did not buy. It lowers the price you need.")
        a, b, c = st.columns(3)
        answers["savings_rate"] = a.number_input("Savings would earn (%)", 0.0, 15.0, 2.5, step=0.1, help="2.5% is what the CPF Ordinary Account pays.") / 100
        answers["profit"] = b.number_input("Profit you want on top ($)", 0, 5_000_000, 0, step=10_000)
        answers["cpf_share"] = c.number_input("Paid from CPF (%)", 0, 100, 100, step=10,
                                              help="Share of the down payment and instalments. It changes how much of the sale is cash, not the profit.") / 100
    return Plan(price=price, years=years, loan=loan, buyer=buyer, **answers)


def target_chart(plan: Plan, value: dict | None) -> alt.LayerChart:
    """The two target prices for every selling year, over the flat's outlook if one was chosen."""
    span = range(MIN_YEARS, max(15, plan.years) + 1)
    rows = []
    for years in span:
        t = target(plan.model_copy(update={"years": years}))
        rows.append({"years": years, "back": t["money_back"], "beat": t["beat_savings"]})
    data = pd.DataFrame(rows)
    x = alt.X("years:Q", title="Years until you sell", axis=alt.Axis(grid=False, format="d", tickMinStep=1),
              scale=alt.Scale(domain=[MIN_YEARS, span[-1]], nice=False))
    tip = [alt.Tooltip("years:Q", title="Years"), alt.Tooltip("back:Q", format="$,.0f", title="Money back"),
           alt.Tooltip("beat:Q", format="$,.0f", title="Beat savings")]
    base = alt.Chart(data).encode(x=x, tooltip=tip)
    axis = alt.Axis(format="$~s", tickCount=5)
    layers = []
    if value:
        fan = pd.DataFrame([{"years": y, **o} for y in span if (o := outlook_at(value, y))])
        layers.append(alt.Chart(fan).mark_area(color=GREY, opacity=0.2).encode(
            x=x, y=alt.Y("low:Q", title=None, axis=axis, scale=alt.Scale(zero=False)), y2="high:Q"))
    last = base.transform_filter(alt.datum.years == span[-1])
    label = dict(align="left", dx=8, fontSize=13, color=GREY)
    layers += [
        base.mark_line(color=BLUE, strokeWidth=2).encode(y=alt.Y("back:Q", title=None, axis=axis, scale=alt.Scale(zero=False))),
        base.mark_line(color=BLUE, strokeWidth=2, strokeDash=[5, 4]).encode(y="beat:Q"),
        base.transform_filter(alt.datum.years == plan.years).mark_circle(color=BLUE, size=90, opacity=1).encode(y="back:Q"),
        base.transform_filter(alt.datum.years == plan.years).mark_circle(color=BLUE, size=90, opacity=1).encode(y="beat:Q"),
        last.mark_text(text="Money back", **label).encode(y="back:Q"), last.mark_text(text="Beat savings", **label).encode(y="beat:Q"),
    ]
    return alt.layer(*layers).properties(height=320, padding={"right": 90})


def show_grid(plan: Plan) -> None:
    st.markdown("#### What to sell for, by year and interest rate" if plan.loan_share else "#### What to sell for, by year")
    goals = {"Get your money back": "money_back", "Beat savings": "beat_savings"}
    goal = st.segmented_control("Goal", list(goals), default="Get your money back", label_visibility="collapsed") or "Get your money back"
    name = "Your rate" if plan.first_rate == plan.later_rate else "Your rates"
    grid = pd.DataFrame(by_year_and_rate(plan, goals[goal]))
    grid["column"] = [("Sell for" if not plan.loan_share else name) if pd.isna(r) else f"{100 * r:.1f}%" for r in grid["rate"]]
    grid["row"] = [f"{y} years" + (" (yours)" if y == plan.years else "") for y in grid["years"]]
    grid["cell"] = [md(f"{rounded(s)} ({100 * r:+.0f}%)") for s, r in zip(grid["sale"], grid["rise"])]
    st.table(grid.pivot(index="row", columns="column", values="cell").loc[grid["row"].unique(), grid["column"].unique()]
             .rename_axis(index="Sell after", columns=None))
    st.caption("In brackets: the change from the price you paid."
               + (f" {name}: {100 * plan.first_rate:.1f}%" + ("" if plan.first_rate == plan.later_rate else f" for {INTRO_YEARS} years, then {100 * plan.later_rate:.1f}%")
                  + ". The other columns keep one rate for the whole loan." if plan.loan_share else ""))


def show_plan(plan: Plan, value: dict | None) -> None:
    t = target(plan)
    extra = f" plus your {rounded(plan.profit)} profit" if plan.profit else ""
    st.markdown(f"### {md(rounded(t['money_back']))} to get your money back")
    st.markdown(md(f"Selling after {plan.years} years for this covers everything you paid{extra}. It needs prices to change by "
                   f"**{100 * t['yearly_growth_money_back']:+.1f}% a year**."))
    st.markdown(f"### {md(rounded(t['beat_savings']))} to beat savings")
    st.markdown(md(f"Your own money could have earned {100 * plan.savings_rate:.1f}% a year instead. Above this price, buying "
                   f"did better than that. It needs **{100 * t['yearly_growth_beat_savings']:+.1f}% a year**."))
    if not plan.monthly_rent_saved:
        st.caption("Rent is not counted. If you would be renting otherwise, add it under the details: it can lower both prices a lot.")

    show_grid(plan)

    ahead = outlook_at(value, plan.years) if value else None
    if ahead:
        st.markdown("#### Is that likely for this flat?")
        sales = {name: if_sold_for(plan, ahead[key]) for name, key in (("Weak", "low"), ("Middle", "mid"), ("Strong", "high"))}
        rows = {"Sells for": "sale", "Profit after all costs": "profit", "Compared with savings": "against_savings"}
        st.table(pd.DataFrame({name: {row: rounded(s[key]) if key == "sale" else signed(s[key]) for row, key in rows.items()}
                               for name, s in sales.items()}).map(md))
        st.caption("Weak, middle and strong come from this flat's outlook. The middle often misses, so plan for the weak case too.")
    elif value:
        st.info("The outlook stops at 10 years, so there is nothing to compare this with. Try 10 years or fewer.")

    st.markdown("#### If you wait longer")
    st.altair_chart(target_chart(plan, value), width="stretch")
    if value:
        st.caption("Grey: the flat's likely range from the outlook, up to 10 years.")

    st.markdown("#### Where the money goes")
    costs = {"Price you paid": plan.price, **t["costs"], **({"Profit you want": plan.profit} if plan.profit else {})}
    costs["Sale price to get your money back"] = t["money_back"]
    st.table(pd.DataFrame({"": costs.keys(), "Amount": [md(f"${v:,.0f}".replace("$-", "−$")) for v in costs.values()]}).set_index(""))
    if plan.loan_share:
        later = f", then ${t['later_instalment']:,.0f}" if abs(t["later_instalment"] - t["first_instalment"]) > 1 and t["later_instalment"] else ""
        st.markdown(md(f"**Monthly instalment:** ${t['first_instalment']:,.0f}{later}."))
    s = if_sold_for(plan, t["money_back"])
    cash = f"{rounded(s['cash'])} is left in cash" if s["cash"] >= 0 else f"you top up {rounded(-s['cash'])} in cash for the selling costs"
    st.markdown(md(f"**On the day you sell for {rounded(t['money_back'])}:** {rounded(s['loan_left'])} repays the loan, "
                   f"{rounded(s['to_cpf'])} goes back to your CPF account and {cash}. The CPF part is still your money."))
    with st.expander("What this assumes"):
        st.markdown(md(
            f"- Rules and rates checked on {CHECKED}. The government can change them.\n"
            "- An ordinary resale flat. Plus and Prime flats have a 10-year minimum stay and other rules.\n"
            "- No seller's stamp duty: it ends after 4 years, and you cannot sell before 5.\n"
            "- No tax on the profit, which is usual when the flat was your home and you do not trade property.\n"
            "- HDB loan: 2.6%, which follows the CPF rate and has not changed for over 20 years. Bank loan: about 2% now for 2 years, then 3%, "
            "which is a guess. Bank rates passed 4% in 2023, so try that too.\n"
            "- Not counted: CPF grants, the resale levy, cash paid above valuation, insurance and early repayment fees.\n"
            "- Already own a home? A married couple with a citizen may get the 20% back by selling the first home within 6 months.\n"
            "- A guide, not financial advice. Check with HDB, IRAS or your bank before you buy."))


def calculator_page() -> None:
    picked = pick_flat(load_service(), "calculator", label="Block, street or town (optional)")
    value = load_service().value(*picked) if picked else None
    if value:
        st.caption(md(f"Estimated at {rounded(value['price']['price'])} today. Change the price below if yours is different."))
        for warning in value["warnings"]:
            st.warning(warning, icon=":material/info:")
    show_plan(ask_plan(value), value)


def show_track_record() -> None:
    record = track_record()
    price = record["price"]
    first, last = (pd.Timestamp(m) for m in price["period"])
    st.markdown("### Today's price")
    st.markdown(f"Tested on {price['sales']:,} sales from {first:%b %Y} to {last:%b %Y}, "
                "each priced using only earlier sales.")
    names = {"model": "This model", "recent_sales": "Recent sales in the same block", "linear": "Simple linear model"}
    st.table(pd.DataFrame([
        {"Method": name, "Average error": f"{price[k]['mape']:.2f}%", "In dollars": md(f"${price[k]['mae']:,}"),
         "Within 10%": f"{price[k]['within_10pct']:.0f}%"} for k, name in names.items()
    ]).set_index("Method"))
    st.markdown(f"The likely range contained the real price {price['range']['contains_actual_pct']:.0f}% of the time. "
                "It aims for 80%.")

    st.markdown("### 5 and 10 year outlook")
    st.markdown("What it would have said in past years, using only what was known then. The range has held so far. "
                "The middle often misses, because it cannot see slumps and booms coming.")
    years = st.segmented_control("Look ahead", [5, 10], default=5, format_func=lambda y: f"{y} years") or 5
    rows = [r for r in record["outlook"] if r["years"] == years]
    st.dataframe(pd.DataFrame([
        {"From": str(r["start"]), "To": str(r["start"] + years), "Weak": r["forecast_pct"][0], "Middle": r["forecast_pct"][1],
         "Strong": r["forecast_pct"][2], "What happened": r["actual_pct"]} for r in rows
    ]), hide_index=True, width="stretch", height="content",
        column_config={c: st.column_config.NumberColumn(format="%+d%%") for c in ("Weak", "Middle", "Strong", "What happened")})

    st.markdown("### What it cannot see")
    st.markdown("Renovation, view, facing, the exact floor (HDB only publishes bands of 3) and how urgent the sale is. "
                "Future rule changes are not in the outlook. This is a personal project, not financial advice. "
                "Data: HDB, SingStat and OneMap.")


st.title("What is this HDB flat worth?")
price_tab, profit_tab, listing_tab, map_tab, record_tab = st.tabs(["Price a flat", "Profit calculator", "Paste a listing", "Price history map", "How accurate is it?"])
with price_tab:
    try:
        picked = pick_flat(load_service(), "price")
        if picked:
            show_value(load_service().value(*picked), "price")
        else:
            st.markdown("Choose a block to see today's price, the reasons behind it, and a 5 and 10 year outlook. "
                        "Not sure of the block? Pick a street or a whole town.")
    except UnknownFlat as exc:
        st.info(str(exc))
with profit_tab:
    try:
        calculator_page()
    except UnknownFlat as exc:
        st.info(str(exc))
with listing_tab:
    try:
        listing_page()
    except UnknownFlat as exc:
        st.info(str(exc))
with map_tab:
    if (MAP_DIR / "data.js").exists():
        st.iframe(load_map())
    else:
        st.info("Run build_map.py to add the map.")
with record_tab:
    show_track_record()
