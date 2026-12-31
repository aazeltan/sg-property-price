# Project context for Claude Code

## What this is
A personal portfolio project. It predicts Singapore HDB resale flat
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

- **Price history map: done.** `build_map.py` writes a static page to
  `data/processed/price_map/`. Growth uses `same_flat_index` (same block and flat
  type, adjusted for floor and size), not medians. It matches HDB's official
  index: 0.99 correlation in yearly changes, both about 8.3x from 1990 to 2026.

- **Today's price model: done.** `train.py` tests on the latest 12 months (retrain
  every 3 months, predict the next 3), then trains on everything and saves
  `models/price_model.joblib`. Scores are in `reports/price_model.json`.
  2026 result: 3.55% average error ($23.9k), against 5.5% for recent same-block sales
  and 7.7% for a linear model. The 80% range held 77% of the time.
- Model choices were made on 2025 sales only. Keep that habit: choose on an earlier
  year and look at the final year once. Tried and dropped: recent nearby sales as an
  input, and weighting recent sales more (no gain). Second round (Dec 2026): XGBoost,
  town-level market trends, units per block, rental share and shops gave nothing;
  CatBoost only wins without the monotone rules (3.20% vs 3.24%). A correction from
  past errors in the same block gives about 0.04 points: not used, too much machinery.
- Primary schools tried and dropped (Dec 2026, on 2025 sales, 2 seeds): distance to the nearest, number within 1 and
  2 km, and the same for SAP/Gifted Education schools. 3.24% error with or without them (differences up to 0.014
  points); flats near SAP/GEP schools no better. Coordinates already cover it, with no jump in errors at 1 km. MOE's Phase 2C
  demand figures were not tested (moe.gov.sg is blocked here). Schools can be located without OneMap by matching postal codes
  to data.gov.sg student care and sports facility maps (179 of 182). Today's school sites were used for all years.
- Floor on error is roughly 2.5% (twin flats differ by 3.4%), so stop tuning; new
  information matters more. Test on Jan 2027+ sales next, as 2026 has been seen twice.
- CatBoost with monotone rules needs a zero-mean target, or it is about 11% off.
- **App: online since 22 Dec 2026 (set up as private)** at https://singapore-property-prices.streamlit.app/. `streamlit_app.py` (page) and `api.py` (FastAPI) are thin
  layers over `PriceService` (`service.py`). Put new logic there, never in the page. The page
  calls it directly, not over HTTP, because Streamlit's free hosting runs one process
  (Hugging Face appears to have dropped free Docker hosting in 2026). `models/price_model.joblib`
  (21 MB) and `data/processed/price_map/` are committed because the host only sees git.
- Hosted on Streamlit Community Cloud, Python 3.12, repo was private at the time, now public: check who can open the app. Every
  committed model adds 21 MB to git for good, so do not commit each retrain: when the monthly
  job is built, move the model to GitHub Releases. Changing a pinned version means retraining.
- Blocks with no past sale borrow facts (`FlatFinder._facts`): 5.3% error, about 3% too low,
  range holds 59%. Test changes on first-time sales, not random hidden blocks (too easy).
  About 450 newer blocks on streets with no resales are not offered; geocoding them needs a token.
- **Listing reader: built, AI version not scored yet.** `listing.py`: Claude (or text patterns when there is no
  `ANTHROPIC_API_KEY`) fills fields with only what the text says, then `check()` matches the block, converts units
  and writes the questions. Keep maths and lookups out of the prompt. `evals/listings.jsonl`: 52 made-up listings
  around real blocks. Change the prompt on `dev` only, score `test` once. Patterns: 45% of test listings ready to price (seen twice now).
- **Street and town prices: done** (`find_all`, `range_across`). Average error 5.2% for a street, 9.1% for a town; ranges held 74%
  and 73%. `lease_from` narrows a place to blocks with e.g. 70 to 79 years left (error 3.9% and 5.4%). The owner prefers simple dropdowns first: listings live in their own tab, not above the form.
- **Profit calculator: done** (`profit.py`). The owner wants sliders with the final price on top. Sale price needed after 5 to 30 years to get money back and to beat savings. Rules and
  rates were checked 26 Dec 2026 (sources in `docs/how-it-works.md`): recheck them and update `CHECKED` when they change. CPF and HDB rates are
  set every quarter. `bought` prices a past purchase with the rules of its year (tables by year in `profit.py`, as of 1 July): add a row when a rule changes. Official sites (iras, hdb, cpf, mas) are blocked here, but a web search limited to those sites works.
- **Instant website: online** at https://sg-property-price.vercel.app, redeployed by Vercel on every push to `main` (`site/`, `vercel.json`, `.vercelignore`). The owner wants portfolio visitors never to meet a sleeping
  app. Every price is stored in advance by `build_site.py` (about 30 minutes; `--towns SERANGOON` for a quick try). Run it after every retrain
  and whenever a price, outlook, scenario or calculator number changes in Python. The sums in `site/sums.js` repeat `profit.py`, `outlook.py` and `service.py`:
  change both, `tests/test_site.py` compares them. Page wording is also repeated in `site/app.js` and `streamlit_app.py`.
  Design chosen by the owner on 31 Dec 2026: plain white, dropdowns on the left, answer on the right, four pages (Price, Profit, Map, About). A colourful version
  with a drawn block, draggable charts and scenario buttons was rejected as confusing, so do not add those back. Show mock-ups before any redesign.
  The chosen flat is in the address (`#price/684B_CHOA_CHU_KANG_CRESCENT/4_ROOM/7/90`): keep old links working. Policy scenarios are in the Streamlit app only.
  The About page is plain HTML in `site/index.html`: update its scores and sales count after a retrain, a test checks the scores.
  Pasting a listing was removed from this site (Dec 2026, owner's request) and stays in the Streamlit app only, so the site needs no server.
  The map page is `src/sgprice/web/price_map.html`; `site/map` and `data/processed/price_map` hold copies, a test checks they match.
  `site/data` adds a few MB to git per rebuild.
- The host swaps files under a running app, so anything cached in `streamlit_app.py` must be keyed on `version()`.
- Say "median", not "typical", in anything the user sees.

- **5 and 10 year outlook: done** (`outlook.py`, backtest in `reports/outlook.json`).
  `same_flat_index` already includes average ageing, so never add the full lease loss on
  top: only the difference from the average flat. The lease curve is forced to steepen as
  the lease shortens; without that it got old blocks the wrong way round before 2017.
  Ranges held from all 37 past starts (target 80%), but do not narrow them: only about 5
  separate 5-year periods exist. Announced rule changes (e.g. SERS/VERS) are not modelled.
- New flat supply tried and dropped as an outlook input (Dec 2026): flats reaching 5 years old, and flats completed in the next
  3 years, as % of all flats, from `hdb_buildings.csv` (standing blocks only). Adding either to the current method did not
  reliably beat it at 1, 2, 3 or 5 years, starts from 2001. Completions look strongly linked to later 5-year growth since 2001
  (-0.82) but not with the 1990s included (+0.09), so do not trust it. Plus/Prime rules cannot be learned from sales: none
  has reached its 10-year minimum stay. Policies belong in labelled "what if" scenarios, not in the forecast.
- **Policy scenarios: done** (`scenarios.py`). Replays of 2013-18, 2021-26 and 2007-12 real market growth for 5 years, then
  usual growth. Cooling and high supply are one scenario because they came together. `train.py` writes
  `reports/real_index.json`, which must stay committed. The Plus/Prime discount is a slider, not an estimate.

## Goal (agreed Dec 2026)
Describe a flat, and get: today's price with a range, a 5 and
10 year outlook, and the reasons. Plus an interactive map and price history.

## Roadmap
1. ~~Data pipeline~~ (full live run done 22 Dec 2026)
2. ~~Map and price history~~ (cooling-measures timeline still to add)
3. ~~Today's price, with a range and SHAP reasons~~
4. ~~Basic app~~ (FastAPI + Streamlit), online.
5. LLM input: turn a listing or description into structured fields, ask for what
   is missing. Hand-labelled eval set (~50 listings), per-field accuracy.
6. ~~5 and 10 year outlook~~ (done early): ageing/lease effect plus low, middle and high market
   scenarios. Never one confident number. Backtest it (e.g. stand in 2011,
   forecast 2016 and 2021).
7. GitHub Actions job: monthly data pull, retrain, drift monitoring.
8. Policy and new-MRT analysis; README with architecture and results; demo video.
Optional later: private condos and landed homes using URA data.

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
- One person works on this and wants everything on `main`: commit and push there directly, no
  feature branches or pull requests. The online app runs from `main`, so run the tests before every push.
- Code lives in `src/sgprice/`; tests in `tests/` (run `python -m pytest`).
- Add a test for every new feature or bug fix.
- Raw and processed data are git-ignored; scripts must be able to rebuild
  everything from the raw CSVs. Exception: the OneMap lookups
  (`data/raw/geocode_cache.csv`, `mrt_stations.csv`) are committed, because they
  take an hour and a token to rebuild. Commit them again when they grow.
- The owner is learning MLE practices: explain engineering
  choices briefly when making them.
- **This repo is public** (seen 22 Dec 2026). Never commit personal details, keys or tokens. The README stays short; detail
  goes in `docs/how-it-works.md`.
