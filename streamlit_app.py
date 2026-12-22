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


def pick_flat(service: PriceService, tab: str, draft: dict | None = None) -> tuple | None:
    """The form. `draft` pre-fills it from a pasted listing. `tab` keeps the two forms apart."""
    address = st.selectbox(
        "Block, street or town", load_addresses(), index=None, placeholder="Type a block, a street or a town",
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
price_tab, listing_tab, map_tab, record_tab = st.tabs(["Price a flat", "Paste a listing", "Price history map", "How accurate is it?"])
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
