# Singapore HDB Resale Price Predictor

Predicts HDB resale prices from flat details and location, explains each
prediction, and looks at how government cooling measures moved prices.

**Status:** data pipeline, price history map and price model done.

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

## Price model

```bash
python train.py     # test on the latest year, then train the final model (~90 seconds)
python predict.py "1D Cantonment Rd" "5 ROOM" --floor 40
```

Tested on all 25,316 sales in 2026, which played no part in building it. The model
was retrained every 3 months on past sales only, as it would be in real use.

| Method | Average error | Within 10% of the real price |
|---|---|---|
| **LightGBM (this model)** | **3.7% ($24.5k)** | **95%** |
| Recent sales in the same block, adjusted for the market | 5.5% ($37.5k) | 86% |
| Linear regression | 7.6% ($52.3k) | 72% |

The price range is meant to contain the real price 80% of the time; in 2026 it did
77% of the time. Errors are larger in towns with few or unusual sales, such as
Marine Parade (6.0%) and Queenstown (5.0%). Full results: `reports/price_model.json`.

The market trend is removed before training and added back at prediction, because
tree models cannot predict prices above those they have seen. Reasons are SHAP
values in dollars. They explain the model, and do not prove what causes prices.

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
src/sgprice/flats.py    looks up town, lease and MRT distance from an address
tests/                  unit tests
```

## Roadmap

1. ~~Data pipeline~~
2. ~~Map and price history~~
3. ~~Today's price, with ranges and reasons~~
4. App online: FastAPI + Streamlit
5. Describe a flat in plain words: LLM parser with an eval set
6. 5 and 10 year outlook with scenarios, backtested
7. Monthly retraining and drift monitoring
