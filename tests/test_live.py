"""The live part of the instant website (api/live.py)."""
import importlib.util
import io
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import joblib
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).parents[1]
ROAD, STREET = "BEDOK NORTH AVENUE 1", "BEDOK NORTH AVENUE 1 (ANY BLOCK)"


@pytest.fixture
def client(service, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    spec = importlib.util.spec_from_file_location("live", ROOT / "api/live.py")
    live = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "live", live)
    spec.loader.exec_module(live)
    monkeypatch.setattr(live, "_load", lambda: service)
    return TestClient(live.app)


def test_reads_checks_and_prices_a_listing(client, service):
    assert client.get("/api/live").json() == {"data_up_to": service.data_up_to, "reader": "rules"}
    ask = lambda **body: client.post("/api/live", json=body)  # noqa: E731
    found = ask(text=f"4 room at blk 3 {ROAD}, 5th floor, $500k").json()
    address = found["draft"]["address"]
    assert address.startswith("3 ") and found["draft"]["asking_price"] == 500_000
    assert ask(listing=found["listing"], address=address).json() == found["draft"]
    want = service.value(address, "4 ROOM", 5, 93)
    assert ask(address=address, flat_type="4 ROOM", floor=5, area_sqm=93).json() == {k: want[k] for k in ("price", "average_flat", "reasons", "warnings")}
    place = ask(address=STREET, flat_type="4 ROOM", floor=5, area_sqm=93, lease_from=70).json()
    assert place["price"] == service.value(STREET, "4 ROOM", 5, 93, 70)["price"]


def test_bad_questions_get_a_clear_answer(client):
    assert client.post("/api/live", json={"address": "1 NOWHERE", "flat_type": "4 ROOM", "floor": 5, "area_sqm": 90}).status_code == 404
    for bad in ({}, {"text": ""}, {"text": "x" * 6001}, {"address": "1 NOWHERE", "flat_type": "4 ROOM", "floor": 0, "area_sqm": 90}):
        assert client.post("/api/live", json=bad).status_code == 422


def test_vercel_installs_the_same_versions_as_everyone_else():
    everyone = (ROOT / "requirements.txt").read_text().splitlines()
    live = tomllib.loads((ROOT / "api/pyproject.toml").read_text())["project"]["dependencies"]
    assert set(live) <= set(everyone)
    assert not [x for x in live if re.match("scipy|scikit|pyarrow|streamlit", x)]


@pytest.mark.skipif(sys.platform != "linux", reason="Vercel runs Linux")
def test_our_copy_of_openmp_loads():
    """LightGBM asks for it by this exact name, so a renamed or missing file would break the website."""
    code = f"import ctypes; lib = ctypes.CDLL({str(ROOT / 'api/lib/libgomp.so.1')!r}); print(lib.omp_get_max_threads() > 0)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "True", out.stderr


def test_model_prices_without_the_libraries_vercel_leaves_out(service, tmp_path):
    saved = io.BytesIO()
    joblib.dump(service, saved)
    assert b"pyarrow" not in saved.getvalue()
    service.save(tmp_path / "m.joblib")
    code = f"""
import sys
class Missing:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('scipy', 'sklearn', 'pyarrow'): raise ModuleNotFoundError(name, name=name)
sys.meta_path.insert(0, Missing())
import importlib.util as u
real = u.find_spec
u.find_spec = lambda name, *a: None if name == 'scipy' else real(name, *a)
sys.path.insert(0, {str(ROOT / 'api')!r})
import live
from pathlib import Path
v = live.PriceService.load(Path({str(tmp_path / 'm.joblib')!r})).value({STREET!r}, '4 ROOM', 5)
print(v['price']['price'], round(sum(v['reasons'].values())))
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    want = service.value(STREET, "4 ROOM", 5)
    assert out.stdout.split() == [str(want["price"]["price"]), str(round(sum(want["reasons"].values())))], out.stderr[-1500:]
