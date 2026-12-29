"""The price model as a web service, for other programs to call:

    uvicorn api:app        # then open http://localhost:8000/docs
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).parent / "src"))

from sgprice.listing import MAX_CHARS  # noqa: E402
from sgprice.profit import Plan, target  # noqa: E402
from sgprice.service import PriceService, UnknownFlat, track_record  # noqa: E402


class Flat(BaseModel):
    address: str = Field(examples=["684B Choa Chu Kang Cres"], max_length=100)
    flat_type: str = Field(examples=["4 ROOM"], max_length=30)
    floor: int = Field(examples=[8], ge=1, le=60)
    area_sqm: float | None = Field(None, description="Default: the block's median size", ge=20, le=400)
    lease_from: int | None = Field(None, description="For a street or town only: 70 keeps blocks with 70 to 79 years left", ge=0, le=90, multiple_of=10)


class Text(BaseModel):
    text: str = Field(examples=["4rm at 684B CCK Cres, 7th floor, 90 sqm, asking $520k"], min_length=1, max_length=MAX_CHARS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load once at start, not on every request
    app.state.service = PriceService.load()
    yield


app = FastAPI(title="HDB resale price", lifespan=lifespan)


@app.exception_handler(UnknownFlat)
async def unknown_flat(request: Request, exc: UnknownFlat) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=404)


# Plain `def`, so FastAPI runs the model in a worker thread and stays responsive
@app.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "data_up_to": request.app.state.service.data_up_to}


@app.get("/flats")
def flats(address: str, request: Request) -> dict:
    """Flat types, sizes and floors in a block."""
    return request.app.state.service.finder.options(address)


@app.post("/value")
def value(flat: Flat, request: Request) -> dict:
    """Today's price with a range, reasons, and the 5 and 10 year outlook."""
    return request.app.state.service.value(flat.address, flat.flat_type, flat.floor, flat.area_sqm, flat.lease_from)


@app.post("/sale-target")
def sale_target(plan: Plan) -> dict:
    """The price to sell for to get your money back, and to beat savings, with the costs behind it."""
    return target(plan)


@app.post("/read-listing")
def read_listing(body: Text, request: Request) -> dict:
    """Fields found in a pasted listing, ready for /value, and questions about what is missing."""
    return request.app.state.service.read_listing(body.text)


@app.get("/track-record")
def record() -> dict:
    return track_record()
