import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.features import (  # noqa: E402
    add_basic_features,
    add_building_features,
    add_location_features,
    haversine_km,
    parse_remaining_lease,
    storey_mid,
)


def sample_rows():
    return pd.DataFrame(
        {
            "month": ["2024-01", "2024-02", "2017-05"],
            "town": ["ANG MO KIO", "PUNGGOL", "BISHAN"],
            "flat_type": ["4 ROOM", "5 ROOM", "MULTI-GENERATION"],
            "block": ["406", 268, "123A"],
            "street_name": ["ANG MO KIO AVE 10", "PUNGGOL FIELD", "BISHAN ST 12"],
            "storey_range": ["10 TO 12", "01 TO 03", "40 TO 42"],
            "floor_area_sqm": [92.0, 112.0, 160.0],
            "flat_model": ["NEW GENERATION", "Premium Apartment", "Multi Generation"],
            "lease_commence_date": [1979, 2016, 1987],
            "remaining_lease": ["54 years 03 months", "91 years", None],
            "resale_price": [520000.0, 650000.0, 900000.0],
        }
    )


def test_parse_remaining_lease():
    assert parse_remaining_lease("61 years 04 months") == pytest.approx(61 + 4 / 12)
    assert parse_remaining_lease("91 years") == 91
    assert parse_remaining_lease(70) == 70
    assert np.isnan(parse_remaining_lease(None))


def test_storey_mid():
    assert storey_mid("10 TO 12") == 11
    assert storey_mid("01 TO 05") == 3


def test_haversine_known_distance():
    # Raffles Place to Changi Airport is roughly 17 km as the crow flies
    assert 15 < haversine_km(1.2840, 103.8515, 1.3644, 103.9915) < 19


def test_basic_features():
    out = add_basic_features(sample_rows())
    assert out["flat_age"].tolist() == [45, 8, 30]
    # missing remaining lease falls back to 99 - age
    assert out.loc[2, "remaining_lease_yrs"] == 69
    assert out["t_months"].tolist() == [408, 409, 328]
    assert (out["price_psf"] > 0).all()


def test_location_features():
    df = add_basic_features(sample_rows())
    coords = pd.DataFrame(
        {
            "block": ["406", "268"],  # third address deliberately missing
            "street_name": ["ANG MO KIO AVE 10", "PUNGGOL FIELD"],
            "lat": [1.3620, 1.4020],
            "lon": [103.8540, 103.9100],
            "postal": ["560406", "820268"],
        }
    )
    mrt = pd.DataFrame(
        {"station": ["ANG MO KIO MRT STATION", "PUNGGOL MRT STATION"],
         "lat": [1.3700, 1.4052], "lon": [103.8495, 103.9024],
         "opened": pd.to_datetime(["1987-11-07", "2003-06-20"])}
    )
    out = add_location_features(df, coords, mrt)
    assert out.loc[0, "nearest_mrt"] == "ANG MO KIO MRT STATION"
    assert out.loc[1, "nearest_mrt"] == "PUNGGOL MRT STATION"
    assert out.loc[0, "dist_mrt_km"] < 1.5
    assert np.isnan(out.loc[2, "dist_mrt_km"])
    assert out.loc[1, "dist_cbd_km"] > out.loc[0, "dist_cbd_km"]


def test_load_combines_old_and_new_formats(tmp_path):
    from sgprice.download import load_resale

    old = pd.DataFrame({  # 1990s format: no remaining_lease, approval dates
        "month": ["1995-06"], "town": ["TAMPINES"], "flat_type": ["4 ROOM"], "block": ["201"],
        "street_name": ["TAMPINES ST 21"], "storey_range": ["04 TO 06"], "floor_area_sqm": [104.0],
        "flat_model": ["MODEL A"], "lease_commence_date": [1985], "resale_price": [210000.0],
    })
    mid = old.assign(month="2016-03", remaining_lease=68, resale_price=420000.0)
    new = sample_rows()
    old.to_csv(tmp_path / "a.csv", index=False)
    mid.to_csv(tmp_path / "b.csv", index=False)
    new.to_csv(tmp_path / "c.csv", index=False)
    new.to_csv(tmp_path / "c_copy.csv", index=False)  # identical file should be skipped

    df = load_resale(sorted(tmp_path.glob("*.csv")))
    assert len(df) == 5
    assert df["date_basis"].tolist()[0] == "approval"
    out = add_basic_features(df)
    assert out.loc[0, "remaining_lease_yrs"] == 99 - (1995 - 1985)
    assert out.loc[1, "remaining_lease_yrs"] == 68
    assert out["flat_model"].nunique() == 4  # casing normalised
    # remaining_lease mixes numbers and text across files; parquet needs one type
    out.to_parquet(tmp_path / "out.parquet")
    assert len(pd.read_parquet(tmp_path / "out.parquet")) == 5


def test_location_join_rejects_duplicate_addresses():
    df = add_basic_features(sample_rows())
    row = {"block": "406", "street_name": "ANG MO KIO AVE 10", "lat": 1.36, "lon": 103.85, "postal": "1"}
    mrt = pd.DataFrame({"station": ["A MRT STATION"], "lat": [1.37], "lon": [103.85],
                        "opened": pd.to_datetime(["1987-11-07"])})
    with pytest.raises(pd.errors.MergeError):
        add_location_features(df, pd.DataFrame([row, row]), mrt)


def test_nearest_mrt_only_counts_stations_open_at_sale():
    rows = sample_rows().iloc[[0] * 5].assign(month=["1987-01", "1995-06", "2003-06", "2003-07", "2010-01"])
    coords = pd.DataFrame({"block": ["406"], "street_name": ["ANG MO KIO AVE 10"],
                           "lat": [1.40], "lon": [103.90], "postal": ["1"]})
    mrt = pd.DataFrame({
        "station": ["NEAR", "FAR", "MIDDLE"], "lat": [1.401, 1.30, 1.41], "lon": [103.90] * 3,
        "opened": pd.to_datetime(["2003-06-20", "1987-11-07", "2009-01-01"]),
    })
    out = add_location_features(add_basic_features(rows), coords, mrt)
    # nothing open yet; then only FAR; NEAR counts from the month after it opens;
    # MIDDLE opens later but is further away, so NEAR stays the nearest
    assert out["nearest_mrt"].tolist() == [None, "FAR", "FAR", "NEAR", "NEAR"]
    assert np.isnan(out.loc[0, "dist_mrt_km"])
    assert out.loc[3, "dist_mrt_km"] == pytest.approx(0.111, abs=0.001)


def test_block_height_joins_despite_different_street_spelling(tmp_path):
    from sgprice.official import load_buildings

    (tmp_path / "hdb_buildings.csv").write_text(
        "blk_no,street,max_floor_lvl,year_completed\n"
        "406,ANG MO KIO AVENUE 10,12,1979\n"
    )
    out = add_building_features(add_basic_features(sample_rows()), load_buildings(tmp_path))
    assert len(out) == 3
    assert out.loc[0, "max_floor"] == 12
    assert np.isnan(out.loc[1, "max_floor"])  # not in HDB's list
