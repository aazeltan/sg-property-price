# Singapore HDB Resale Price Predictor

Predicts HDB resale prices from flat details and location, explains each
prediction, and looks at how government cooling measures moved prices.

**Status:** data pipeline and price history map done.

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
tests/                  unit tests
```

## Roadmap

1. ~~Data pipeline~~
2. ~~Map and price history~~
3. Today's price: time-based split, linear baseline, then LightGBM, with ranges and reasons
4. App online: FastAPI + Streamlit
5. Describe a flat in plain words: LLM parser with an eval set
6. 5 and 10 year outlook with scenarios, backtested
7. Monthly retraining and drift monitoring
