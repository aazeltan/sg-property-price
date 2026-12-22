# Project context for Claude Code

## What this is
A portfolio project for Aazel (Data Scientist at Meta, moving toward ML
engineering / AI engineering roles). It predicts Singapore HDB resale flat
prices, explains each prediction, and analyses how government cooling
measures moved prices. It should read as an **MLE project, not a DS
notebook**: clean code, tests, a deployed app, automated retraining.

## Current status
- **Phase 1 (data pipeline): code written, tests pass.** `build_dataset.py`
  loads every CSV in `data/raw/resale/`, engineers features, geocodes
  addresses with OneMap and writes `data/processed/hdb_resale_features.parquet`.
- Verified on all five real files, Jan 1990 to Dec 2026: 993,585 rows, 10,045
  unique addresses, no missing months or overlapping files.
- OneMap works live with a token (`ONEMAP_TOKEN`, expires after 3 days; never
  commit it). Results only count if block and road both match, so demolished
  blocks have no coordinates.
- MRT distances only count stations open at the start of the sale month. Dates
  are in `src/sgprice/data/station_openings.csv` (from Wikipedia, one row per
  station code). Stations not in it are treated as not open: add a row when one opens.
- Sales in demolished blocks are kept with blank coordinates. Skip them only for
  maps and MRT distances; do not fill them with guesses.
- Planned: station announcement dates, to measure price effects before opening.

## Roadmap
1. ~~Data pipeline~~ (full live run done 22 Dec 2026)
2. Exploration and charts: price trends by town and flat type, lease decay,
   a map, and a cooling-measures timeline. Adjust prices for inflation (or use
   HDB's resale price index) before comparing across decades.
3. Model: **time-based train/test split** (train on older sales, test on the
   most recent months), linear baseline, then LightGBM; report MAE and MAPE;
   prediction ranges via quantile regression. Likely train mainly on recent
   years; the long history is mainly for analysis.
4. SHAP explanations per prediction; policy-period analysis.
5. FastAPI endpoint + Streamlit frontend, deployed to a free tier.
6. LLM listing parser: paste listing text, extract structured fields, feed the
   model. Build a hand-labelled eval set (~50 listings) and measure per-field
   accuracy.
7. GitHub Actions job: monthly data pull, retrain, drift monitoring.
8. Polish: README with architecture diagram and results, demo video, post.
Optional later: private condos using URA data.

## Decisions and rules
- **Never use `price_psf` as a model input.** price = psf x area, so it leaks
  the target. It exists only for charts.
- **Keep exact duplicate rows.** The 2017+ file has 319 of them; identical
  flats can genuinely sell in the same block, month and price. Only identical
  *files* are skipped.
- Before Mar 2012 HDB dates sales by approval date, after by registration date
  (`date_basis` column).
- Remaining lease is missing before 2015; it is filled as 99 - flat age.
- Do not scrape listing sites (PropertyGuru etc.); users paste listing text.
- Start with HDB only. Add private property later, if at all.

## Working conventions
- Code lives in `src/sgprice/`; tests in `tests/` (run `python -m pytest`).
- Add a test for every new feature or bug fix.
- Raw and processed data are git-ignored; scripts must be able to rebuild
  everything from the raw CSVs. Exception: the OneMap lookups
  (`data/raw/geocode_cache.csv`, `mrt_stations.csv`) are committed, because they
  take an hour and a token to rebuild. Commit them again when they grow.
- Aazel is a data scientist learning MLE practices: explain engineering
  choices briefly when making them.
- Aazel should check Meta's outside-work/IP policy before the repo goes public.
