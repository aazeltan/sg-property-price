import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.history import ALL_TOWNS, build_history  # noqa: E402
from sgprice.mapdata import build_map_data, simplify  # noqa: E402
from sgprice.official import load_cpi, load_hdb_index  # noqa: E402

SQUARE = {"features": [{"geometry": {"type": "Polygon", "coordinates": [
    [[103.8, 1.3], [103.85, 1.3], [103.9, 1.3], [103.9, 1.4], [103.8, 1.4], [103.8, 1.3]]]}}]}


def test_simplify_keeps_corners_and_drops_points_on_a_line():
    ring = np.array(SQUARE["features"][0]["geometry"]["coordinates"][0])
    out = simplify(ring, 0.001).tolist()
    assert [103.85, 1.3] not in out
    assert len(out) == 5


def test_map_data_has_gaps_and_only_located_blocks():
    n = 30
    base = {"town": "BEDOK", "flat_type": "4 ROOM", "street_name": "AVE 1", "storey_mid": 5.0,
            "floor_area_sqm": 90.0, "lease_commence_date": 1980}
    df = pd.concat([
        pd.DataFrame({**base, "block": ["1"] * n, "year": y, "month": pd.Timestamp(y, 1, 1),
                      "resale_price": 1e5 * (y - 1999), "lat": 1.33, "lon": 103.93})
        for y in (2000, 2002)
    ] + [pd.DataFrame({**base, "block": ["2"], "year": 2002, "month": pd.Timestamp(2002, 5, 1),
                       "resale_price": 3e5, "lat": np.nan, "lon": np.nan})])  # demolished
    data = build_map_data(df, build_history(df), pd.Series({2000: 100, 2001: 101, 2002: 102}), SQUARE)
    assert data["years"] == [2000, 2001, 2002]
    assert data["cells"][ALL_TOWNS]["4 ROOM"]["index"] == [1.0, None, 3.0]
    assert data["blocks"] == [[103.93, 1.33, 1980, 0]]
    assert "NaN" not in json.dumps(data)  # would break the page


def test_official_indexes_are_averaged_by_year(tmp_path):
    (tmp_path / "hdb_resale_index.csv").write_text("quarter,index\n1990-Q1,24\n1990-Q2,26\n1991-Q1,30\n")
    (tmp_path / "cpi_quarterly.csv").write_text("DataSeries,20262Q,20261Q,20254Q\nAll Items,103,101,100\nFood,1,1,na\n")
    assert load_hdb_index(tmp_path).to_dict() == {1990: 25, 1991: 30}
    assert load_cpi(tmp_path).to_dict() == {2025: 100, 2026: 102}
