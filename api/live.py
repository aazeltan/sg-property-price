"""The live part of the instant website, run by Vercel: reads a pasted listing and prices it with the model.

Everything else on that site is worked out in advance. Pasted text cannot be, so this one function loads the
model when someone needs it. It has a single address, /api/live, and three kinds of question.
Vercel installs only `api/pyproject.toml`, which leaves out what is only needed for training: the limit here is 225 MB.
"""
from __future__ import annotations

import ctypes
import sys
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from threading import Lock
from types import ModuleType

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


def with_openmp() -> None:
    """LightGBM needs a small system library that Vercel's servers lack. Load our copy if there is none."""
    try:
        ctypes.CDLL("libgomp.so.1")
    except OSError:
        ctypes.CDLL(str(Path(__file__).parent / "lib/libgomp.so.1"))


def without_scipy() -> None:
    """LightGBM imports SciPy for sparse tables, which we never use. A stand-in saves 110 MB and start-up time."""
    sparse = ModuleType("scipy.sparse")
    for name in ("spmatrix", "csr_matrix", "csc_matrix"):
        setattr(sparse, name, type(name, (), {}))
    scipy = ModuleType("scipy")
    scipy.sparse = sparse
    sys.modules.update({"scipy": scipy, "scipy.sparse": sparse})


if sys.platform == "linux":
    with_openmp()
if find_spec("scipy") is None:
    without_scipy()
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from sgprice.listing import MAX_CHARS, Listing, connect  # noqa: E402
from sgprice.service import PriceService, UnknownFlat  # noqa: E402

app = FastAPI(title="HDB listing reader", docs_url=None, redoc_url=None, openapi_url=None)
loading = Lock()


@lru_cache(maxsize=1)
def _load() -> PriceService:
    return PriceService.load()


def service() -> PriceService:
    """Loaded once, then kept while Vercel keeps this copy of the program running."""
    with loading:  # two visitors at once should not load it twice
        return _load()


class Read(BaseModel):
    """What does this text say?"""

    text: str = Field(min_length=1, max_length=MAX_CHARS)


class Check(BaseModel):
    """What is still missing, now that the person has chosen the block?"""

    listing: Listing
    address: str = Field(max_length=100)


class Price(BaseModel):
    """What is this flat worth?"""

    address: str = Field(max_length=100)
    flat_type: str = Field(max_length=30)
    floor: int = Field(ge=1, le=60)
    area_sqm: float = Field(ge=20, le=400)
    lease_from: int | None = Field(None, ge=0, le=90, multiple_of=10)


@app.exception_handler(UnknownFlat)
async def unknown_flat(_request, exc: UnknownFlat) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.get("/{path:path}")
def wake(path: str) -> dict:
    """Called when the tab opens, so the model is ready by the time the text is pasted."""
    return {"data_up_to": service().data_up_to, "reader": "claude" if connect() else "rules"}


@app.post("/{path:path}")
def ask(path: str, body: Read | Check | Price) -> dict:
    s = service()
    if isinstance(body, Read):
        return s.read_listing(body.text)
    if isinstance(body, Check):
        return s.check_listing(body.listing, body.address)
    v = s.value(body.address, body.flat_type, body.floor, body.area_sqm, body.lease_from)
    return {k: v[k] for k in ("price", "average_flat", "reasons", "warnings")}  # the page already has the rest
