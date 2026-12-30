# What is this HDB flat worth?

**[Open the website](https://sg-property-price.vercel.app)** (opens at once) · [Streamlit version](https://singapore-property-prices.streamlit.app/) (may take a minute to wake)

Pick a Singapore HDB flat, or paste a listing, and get today's price with a likely range, the reasons
behind it, and a 5 and 10 year outlook. Built on 993,585 resale transactions from 1990 to 2026.

![The app pricing a 4 room flat, with a range and the reasons in dollars](docs/app.png)

## Results

Tested on all 25,316 sales in 2026, each priced using only earlier sales:

| Method | Average error | Within 10% of the real price |
|---|---|---|
| **This model (LightGBM)** | **3.6% ($23.9k)** | **96%** |
| Recent sales in the same block | 5.5% ($37.6k) | 86% |
| Linear regression | 7.7% ($52.9k) | 71% |

Near-identical flats differ by about 3.4%, so even a perfect model would be off by roughly 2.5%.

## What it does

- **Price today:** an estimate, a range that aims to hold 80% of the time (77% in 2026), and the reasons in dollars.
- **No exact block needed:** pick a street or a whole town instead, for a wider estimate (5% and 9% average error).
  Adding the years of lease left cuts that to 4% and 5%.
- **Profit calculator:** what you must sell for after some years to get your money back, or to beat leaving it in savings.
  Counts stamp duty, loan interest, agents and fees, shows it by year and interest rate, and compares it with the outlook.
  Already bought? Give the year to see your costs so far, using the tax rules of that year.
- **Outlook:** weak, middle and strong cases for 5 and 10 years, checked against every starting year since 2001.
- **What if policies change:** replays of real periods, such as the 2013 cooling measures. Scenarios, not forecasts.
- **Paste a listing:** fills in the form, asks about anything missing, and compares the asking price. Uses Claude when a
  key is set, otherwise text patterns. The Claude version has not been scored yet.
- **Price history map:** growth by town and flat type since 1990, comparing the same flats over time.

![Map of price growth by town](docs/map.png)

## How it fits together

```mermaid
flowchart LR
    A[data.gov.sg sales] --> C[build_dataset.py]
    B[OneMap locations] --> C
    C --> D[train.py]
    D --> E[Saved model]
    E --> F[PriceService]
    F --> G[Streamlit app]
    F --> I[build_site.py: every price in advance]
    I --> J[Instant website]
    F --> H[Web service: FastAPI]
    F --> K[Live listing reader: Vercel function]
    K --> J
```

Choices, tests and limits are explained in **[how it works](docs/how-it-works.md)**.

## Run it

The trained model is included, so the app works straight away:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run streamlit_app.py    # the web page
uvicorn api:app                   # the web service, docs at /docs
python -m http.server -d site     # the instant website, on http://localhost:8000 (without pasted listings)
python -m pytest                  # the tests
```

To rebuild everything, put the CSV files from the
[HDB resale collection](https://data.gov.sg/dataset/resale-flat-prices) into `data/raw/resale/`, then:

```bash
python build_dataset.py && python build_map.py && python train.py && python build_site.py
```

Known addresses are already located. New ones need a free [OneMap](https://www.onemap.gov.sg/apidocs/register)
token, set as `ONEMAP_TOKEN` (it lasts 3 days).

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
src/sgprice/profit.py   stamp duty, loan and the sale price needed for a profit
streamlit_app.py        the web page
api.py                  the web service
api/live.py             reads and prices pasted listings on the instant website
build_site.py           works out every price in advance for the instant website
src/sgprice/site.py     what goes into those files
site/                   the instant website: page, sums in JavaScript, and data
src/sgprice/service.py  everything the app can answer about one flat
src/sgprice/flats.py    looks up town, lease and MRT distance from an address
src/sgprice/listing.py  reads a pasted listing, checks it, asks what is missing
evals/                  labelled listings and the script that scores the readers
tests/                  unit tests
```

## Next

- Score the Claude listing reader
- Retrain every month and watch for falling accuracy

## Data and limits

Sales, block facts and price indexes are from data.gov.sg (HDB, SingStat, URA), locations from OneMap, and station opening
dates from Wikipedia. The model cannot see renovation, view, facing or the exact floor. This is a personal
project, not financial advice.
