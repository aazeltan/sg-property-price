# How it works

The detail behind the [README](../README.md): choices made, tests run and known limits.

## Price model

```bash
python train.py     # test on the latest year, then train the final model (~3 minutes)
python predict.py "1D Cantonment Rd" "5 ROOM" --floor 40
```

Tested on all 25,316 sales in 2026. Every design choice was made on 2025 sales. The model
was retrained every 3 months on past sales only, as it would be in real use.

| Method | Average error | Within 10% of the real price |
|---|---|---|
| **LightGBM (this model)** | **3.6% ($23.9k)** | **96%** |
| Recent sales in the same block, adjusted for the market | 5.5% ($37.6k) | 86% |
| Linear regression | 7.7% ($52.9k) | 71% |

The price range is meant to contain the real price 80% of the time; in 2026 it did
77% of the time. Errors are larger in towns with few or unusual sales, such as
Marine Parade (6.0%) and Queenstown (4.9%). Full results: `reports/price_model.json`.

The market trend is removed before training and added back at prediction, because
tree models cannot predict prices above those they have seen. Reasons are SHAP
values in dollars. They explain the model, and do not prove what causes prices.

### Choosing the model

Average error on 2025 sales, retraining every quarter:

| Version | Error |
|---|---|
| First version of LightGBM | 3.41% |
| XGBoost, same information plus building facts | 3.40% |
| LightGBM with bigger trees and block height | 3.32% |
| **The same, following half of the recent market trend (used)** | **3.24%** |
| CatBoost with the trend, but no pricing rules | 3.20% |
| CatBoost with the trend and pricing rules | 3.50% |

The pricing rules say a bigger, higher or longer-lease flat is never cheaper, all
else equal. Without them CatBoost scores slightly better but breaks the rules for
some flats, and it trains about 6 times slower. The gain did not justify that.

Near-identical flats sold in the same quarter of 2025 differ by about 3.4%, so
even a perfect model on this data would be off by roughly 2.5%.

The 2026 score of the first version (3.66%) was already known when this version was
built. Nothing was chosen using it, but sales from January 2027 will be the first
completely fresh test.

### What the main choices cost

Measured on 30 December 2026, on 2025 sales, one run each. The model in use scores 3.24%.

| Instead of | Error |
|---|---|
| No pricing rules | 3.20% |
| Training from 2012, not 2017 | 3.27% |
| Training from 2021, not 2017 | 3.22% |
| A random split, not by date (a quarter of 2025 sales held out) | 3.13%, too good: it learns from later sales nearby |

### Tried and left out

Tested on 2025 sales. None made a real difference, so the simpler model stayed.

- Distance to primary schools, and to Special Assistance Plan and Gifted Education schools: coordinates already cover it
- Recent sales nearby, trends for each town, units per block, share of rental flats, shops in the block

## Streets and towns

If the exact block is not known, the app prices the same flat in every block of the street or town that has that flat type
and floor, and shows the median. The range covers all those blocks. Checked on 300 random sales from October to December
2025, using a model trained only on earlier sales:

| Known | Average error | Within 10% | Range held (aim: 80%) |
|---|---|---|---|
| Street | 5.2% | 87% | 74% |
| Street and years of lease left | 3.9% | 95% | 75% |
| Town only | 9.1% | 65% | 73% |
| Town and years of lease left | 5.4% | 87% | 74% |

Blocks in one town can have 45 or 95 years of lease left, so the price can be narrowed to blocks with 50 to 59 years left, 60 to 69 and so on.
An exact block needs no such choice: its lease is a fact.

## Blocks with few or no sales

The app offers 10,131 blocks. 278 of them have never had a resale, so they borrow location from a
neighbouring block, and size and flat model from flats of a similar age. Checked on blocks
and flat types that sold for the first time in 2026: 5.3% average error with the real size, 5.6% with
the median size, about 3% too low on average, and the range held 59% of the time. The app
says so when it happens.

## 5 and 10 year outlook

`predict.py` also prints a weak, middle and strong scenario, in future dollars and in
today's money. Nobody can predict the market 10 years out, so it never gives one number.

- **Market:** the size of past yearly swings after inflation, with recent years counting
  more. The middle assumes half of past growth above inflation continues.
- **Ageing:** each year of lease lost costs about 0.9% of the price above 60 years
  left, 1.7% below that, and more under 40. The price index follows the same
  blocks, so it already includes ageing; only the difference from an average flat is applied.
- **Inflation:** the average of the last 20 years (2.2% a year).

Checked by standing in every year since 2001 and using only what was known then. Actual
average growth landed inside the range from all 21 starting years for 5 years, and all 16
for 10 years. The range aims for 80%, so it is probably too wide, but those years overlap:
there are only about 5 separate 5-year periods, too few to tighten it safely. The middle
is a rough guide: the median miss was 21% after 5 years and 28% after 10. It missed the 2013 to 2018 fall (forecast +24%, actual -17%).

The scenario method was itself picked by comparing six on these same years. Full
results: `reports/outlook.json`.

### What if policies change?

The app also replays three real five-year periods: strong cooling measures with many new flats (2013 to 2018), cooling
measures that did not stop prices (2021 to 2026) and a shortage of new flats (2007 to 2012). After 5 years, growth returns
to the main outlook. These are labelled as scenarios, not forecasts: policies were never the only cause, and
adding flat supply to the forecast did not reliably improve it on past years. A separate slider shows a Plus or Prime
discount. It is the user's guess, since none of those flats has resold yet.

## Profit calculator

Finds the sale price where everything paid comes back: price, stamp duty, loan interest, agents, fees and renovation. A second,
higher price also covers what your own money (down payment, costs and instalments) would have earned in savings. Both are solved
exactly, not by trial, because only the selling agent's fee depends on the sale price.

Rules and rates, checked on 26 December 2026. The official pages were read through a search tool, not opened directly.

| Item | Used | Source |
|---|---|---|
| Buyer's Stamp Duty | 1% of the first $180k, 2% of the next $180k, 3% of the next $640k, 4% of the next $500k, then 5% and 6% | [IRAS](https://www.iras.gov.sg/taxes/stamp-duty/for-property/buying-or-acquiring-property/buyer's-stamp-duty-(bsd)) |
| Additional Buyer's Stamp Duty | 0% for a citizen's only home, 5% for permanent residents, 20% for a citizen's second home | [IRAS](https://www.iras.gov.sg/taxes/stamp-duty/for-property/buying-or-acquiring-property/additional-buyer's-stamp-duty-(absd)) |
| Seller's Stamp Duty | None: it ends after 4 years, before a flat can be sold | [MAS](https://www.mas.gov.sg/news/media-releases/2025/extension-of-the-holding-period-of-sellers-stamp-duty-and-higher-ssd-rates) |
| Minimum stay | 5 years | [HDB](https://www.hdb.gov.sg/e-resale/resale-purchase-of-an-hdb-resale-flat) |
| HDB loan | 2.6%, up to 75% of the price, up to 25 years | [HDB rate](https://www.hdb.gov.sg/hdb-pulse/news/2026/cpf-interest-rates-from-1-january-to-31-march-2027-and-basic-healthcare-sum-for-2027), [HDB limit](https://www.hdb.gov.sg/hdb-pulse/news/2024/measures-to-cool-the-hdb-resale-market-and-provide-more-support-for-first-time-home-buyers), [MoneySense](https://www.moneysense.gov.sg/buying-a-property-how-much-can-you-afford/) |
| Bank loan | 3% on average, a guess between today's 2% (2-year fixed rate for HDB flats) and the 4% or more of 2023. A slider changes it. The web service can also take one rate for the first 2 years and another after | [Rates, Dec 2026](https://ohmyhome.com/en-sg/blog/fed-rate-hike-december-2026-singapore-home-loans) |
| CPF Ordinary Account | 2.5% | [CPF](https://www.cpf.gov.sg/member/infohub/news/news-releases/cpf-interest-rates-from-1-january-to-31-march-2027-and-basic-healthcare-sum-for-2027) |
| CPF refund on sale | Everything used plus 2.5% a year. No cash top-up if sold at market value | [CPF](https://www.cpf.gov.sg/member/home-ownership/using-your-cpf-to-buy-a-home/cpf-refund-when-selling-or-transferring-property) |
| Agents | 1% to buy, 2% to sell, plus 9% GST. Negotiable | [Guide](https://propertynet.sg/real-cost-selling-hdb-2026-agent-fees-legal-hidden-deductions/) |
| Legal and admin fees | Rounded guesses: about $1,300 to buy and $500 to sell through HDB, $2,800 each with a private lawyer | [HDB fee rules](https://sso.agc.gov.sg/SL/HDA1959-R2), [CPF](https://www.cpf.gov.sg/member/infohub/educational-resources/hdb-option-fee-and-housing-expenses-you-should-know) |
| Tax on the profit | None, unless you trade property | [IRAS](https://www.iras.gov.sg/taxes/individual-income-tax/basics-of-individual-income-tax/what-is-taxable-what-is-not/gains-from-sale-of-property-shares-and-financial-instruments) |

### If you already bought

Give the year of purchase to see the costs so far: stamp duty, agent, legal fees, renovation, loan interest and running costs, with the
loan still owed and the CPF to put back. Selling years then count from today, and a separate loan rate covers the years ahead.

The rules of the purchase year apply, taken as they stood on 1 July because only the year is asked:

| Rule | By year of purchase | Source |
|---|---|---|
| Buyer's Stamp Duty | Up to 3% before 2018, up to 4% from 2018, up to 6% from 2023 | [IRAS](https://www.iras.gov.sg/quick-links/tax-rates/stamp-duty) |
| Additional duty, permanent resident's first home | 0%, then 5% from 2013 | [IRAS](https://www.iras.gov.sg/taxes/stamp-duty/for-property/buying-or-acquiring-property/additional-buyer's-stamp-duty-(absd)) |
| Additional duty, citizen's second home | 0%, 7% from 2013, 12% from 2019, 17% from 2022, 20% from 2023 | Same |
| GST on the buying agent's fee | 3%, 4% from 2003, 5% from 2004, 7% from 2007, 8% from 2023, 9% from 2024 | [IRAS](https://www.iras.gov.sg/quick-links/tax-rates/goods-and-services-tax-(gst)-rates) |

Purchases start in 2000 because the HDB loan rate (2.6%) and CPF rate (2.5%) have been the same since 1999. That start date, the 90% loan
limit before Dec 2021 and the 0% additional duty before 2013 are from general knowledge: the searches did not return an official page for them.
Bank rates differed for every buyer, so the 2% average so far is only a starting point for the slider.

Left out: CPF grants, the resale levy, cash above valuation, insurance, early repayment fees, and Plus and Prime rules. Between 0, 5
and 10 years the outlook is filled in smoothly; only 5 and 10 years were checked against the past.

## The instant website

The free host puts the Streamlit app to sleep after 12 hours without visitors. `site/` is a second version that
never sleeps, because it has no server: `build_site.py` works out every price in advance and the page looks them up.

A price depends on four things: block, flat type, floor band and size. The first three have about 97,000 combinations,
few enough to store. For size, it stores the smallest, median and largest flat sold in the block and fills in between.
On 3,000 sales in 2026 that was 0.04% from the live model on average, and 6% at worst. Storing the median size only was 0.64%
and 23.5%. At sizes picked at random, which rarely sell, the gap averages about 1%, and was up to 5% in a check of 39. Reasons are stored for the median size; at other sizes the difference is added to "Size and flat type".

Streets and towns are stored too, for each group of leases and at five sizes, with a new entry wherever a shorter block drops out as the floor rises. Each town is its own file, so a visitor downloads only the one they pick.
Past sales load separately, after the price.

The outlook and the profit calculator run in the visitor's browser, so their sums exist twice: in Python and in
`site/sums.js`. `tests/test_site.py` runs the JavaScript and compares it with Python, so the two cannot drift apart unnoticed.
The rules and rates come from Python, so they are only written once.

Rebuild it after every retrain: `python build_site.py` takes about 30 minutes, mostly on the reasons.

### The live part

Pasted listings cannot be worked out in advance, so they use one small Python program, `api/live.py`, which Vercel starts when
someone opens that tab. It reads the text and prices the exact flat with the model. Everything else on the site keeps working without it.
The page shows the stored price at once and replaces it when the live one arrives, or says so if none comes.

Vercel's build stops at 225 MB of program and libraries. The full set is about 500 MB, so the live part leaves out what only training needs:
pyarrow, scikit-learn and SciPy. LightGBM asks for SciPy but uses it only for sparse tables, so `live.py` gives it an empty
stand-in. It also brings its own copy of OpenMP (`api/lib`), a system library that LightGBM needs and Vercel's servers lack. Tests check that prices are the same without these libraries. Run locally from Vercel's own build, the model loads in
about 2 seconds and then answers in under 0.1. The first visitor after a quiet spell waits for that load.

## Pasting a listing

Paste a listing, or describe a flat in your own words, and the app fills in the form, asks about anything
missing or impossible, and compares the asking price with the estimate.

1. **Read.** A language model (Claude) fills a fixed set of fields with only what the text says.
2. **Check.** Ordinary code converts units, matches the address to a real block and writes the questions. The
   model does no maths and no lookups, so it cannot invent a block.

Without a key, or if the service is down, a simpler reader built from text patterns is used instead. Phone numbers and
emails are removed before anything is sent. To turn the AI reader on, set `ANTHROPIC_API_KEY` (online: in the
app's Secrets, or the Vercel project's Environment Variables). Never commit the key.

`evals/listings.jsonl` has 52 labelled listings: 14 to develop on, 38 to test on. They are made up around
real blocks, not copied from listing sites, so expect real ones to be somewhat harder.

```bash
python evals/run_listings.py --reader rules --split test
python evals/run_listings.py --reader claude --split test   # needs the key, costs money
```

"Ready to price" means every field that affects the estimate is right. The text patterns manage 45% of the test
listings, up from 37% before they learned more casual wording from the 14 development listings (scores in `reports/listing_reader.json`).

## Features

| Feature | Notes |
|---|---|
| `floor_area_sqm`, `flat_type`, `flat_model`, `town` | From the raw data |
| `storey_mid` | Middle of the storey range, e.g. "10 TO 12" becomes 11 |
| `remaining_lease_yrs`, `flat_age` | Lease decay is a big price driver |
| `t_months` | Months since Jan 1990, for the market trend |
| `date_basis` | Before Mar 2012 HDB dates sales by approval date, after by registration date |
| `dist_mrt_km`, `nearest_mrt` | Distance to the nearest MRT/LRT station open at the time of sale |
| `dist_cbd_km` | Distance to Raffles Place |

`price_psf` is in the dataset for charts only. It is **not** a model input:
price = psf x area, so using it would leak the answer.
