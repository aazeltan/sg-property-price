# Singapore HDB Resale Price Predictor

Predicts HDB resale prices from flat details and location, explains each
prediction, and looks at how government cooling measures moved prices.

**Status:** data pipeline, price history map, price model, 5/10 year outlook and app done and online (private for now).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest            # check everything works
python build_dataset.py --sample 2000   # quick trial run
python build_dataset.py                 # full dataset
python build_map.py                     # price history map, open data/processed/price_map/index.html
```

Coordinates for every address up to Dec 2026 are already in `data/raw/`, so a
build takes seconds. Only new addresses are looked up through OneMap, which needs
a free account: [register](https://www.onemap.gov.sg/apidocs/register), get an
access token, and set it as `ONEMAP_TOKEN`. Tokens expire after 3 days; if one
expires mid-run, set a new one and rerun to resume.

Put every resale CSV from the
[HDB Resale Flat Prices collection](https://data.gov.sg/dataset/resale-flat-prices)
into `data/raw/resale/` (any file names). All five files, 1990 to today, are
combined automatically. If the folder is empty, the Jan 2017 onwards file is
downloaded through the API.

## App

```bash
python build_dataset.py && python build_map.py && python train.py   # once
streamlit run streamlit_app.py    # the web page
uvicorn api:app                   # the same answers as a web service, docs at /docs
```

Pick a block, flat type, floor and size to get today's price with a range, the reasons in
dollars, past sales in the block and the 5 and 10 year outlook. Other tabs show the price
history map and how accurate it all is.

The page and the API are thin layers over one class, `PriceService`, saved as a single file
with everything needed at run time (30 MB, loads in a second, about 0.1 seconds per flat).

The app offers 10,131 blocks. 278 of them have never had a resale, so they borrow location from a
neighbouring block, and size and flat model from flats of a similar age. Checked on blocks
and flat types that sold for the first time in 2026: 5.3% average error with the real size, 5.6% with
the median size, about 3% too low on average, and the range held 59% of the time. The app
says so when it happens.

**Hosting:** Streamlit Community Cloud runs `streamlit_app.py` straight from this repo and
updates on every push. The trained model and the map are committed because the host only sees
what is in git. Library versions are pinned, because a saved model may not load in another version.

### Pasting a listing

Paste a listing, or describe a flat in your own words, and the app fills in the form, asks about anything
missing or impossible, and compares the asking price with the estimate.

1. **Read.** A language model (Claude) fills a fixed set of fields with only what the text says.
2. **Check.** Ordinary code converts units, matches the address to a real block and writes the questions. The
   model does no maths and no lookups, so it cannot invent a block.

Without a key, or if the service is down, a simpler reader built from text patterns is used instead. Phone numbers and
emails are removed before anything is sent. To turn the AI reader on, set `ANTHROPIC_API_KEY` (online: in the
app's Secrets). Never commit the key.

`evals/listings.jsonl` has 52 labelled listings: 14 to develop on, 38 to test on. They are made up around
real blocks, not copied from listing sites, so expect real ones to be somewhat harder.

```bash
python evals/run_listings.py --reader rules --split test
python evals/run_listings.py --reader claude --split test   # needs the key, costs money
```

"Ready to price" means every field that affects the estimate is right. The text patterns manage 37% of the test
listings (scores in `reports/listing_reader.json`).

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

## Data

| Source | What |
|---|---|
| data.gov.sg | HDB resale transactions, 1990 onwards |
| OneMap API | Coordinates for each block and every MRT/LRT station |
| Wikipedia | Opening date of each station, by line (`src/sgprice/data/station_openings.csv`) |

## Features (Phase 1)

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

## Project layout

```
build_dataset.py        one command to build data/processed/hdb_resale_features.parquet
src/sgprice/download.py loads and combines the resale CSVs
src/sgprice/geocode.py  OneMap geocoding with a cache
src/sgprice/features.py feature engineering
build_map.py            builds the price history map page
src/sgprice/history.py  price index that compares the same flats over time
src/sgprice/official.py HDB price index, inflation and map outlines from data.gov.sg
src/sgprice/mapdata.py  compact data for the map; web/price_map.html is the page
train.py, predict.py    train and test the price model; price one flat
src/sgprice/model.py    price, range and reasons
src/sgprice/evaluate.py tests on future sales, and the simple methods to beat
src/sgprice/outlook.py  5 and 10 year scenarios, and their backtest
src/sgprice/scenarios.py what-if replays of past policy periods
streamlit_app.py        the web page
api.py                  the web service
src/sgprice/service.py  everything the app can answer about one flat
src/sgprice/flats.py    looks up town, lease and MRT distance from an address
src/sgprice/listing.py  reads a pasted listing, checks it, asks what is missing
evals/                  labelled listings and the script that scores the readers
tests/                  unit tests
```

## Roadmap

1. ~~Data pipeline~~
2. ~~Map and price history~~
3. ~~Today's price, with ranges and reasons~~
4. ~~App online: web page and API~~
5. Describe a flat in plain words: LLM parser with an eval set
6. ~~5 and 10 year outlook with scenarios, backtested~~
7. Monthly retraining and drift monitoring
