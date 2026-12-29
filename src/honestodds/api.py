"""Local web server. No network calls, no accounts, nothing stored."""

from __future__ import annotations

import argparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import service
from .config import CFG, HORIZONS, ROOT, TEST_START

app = FastAPI(title="HonestOdds", docs_url="/docs")
WEB = ROOT / "web"


class Question(BaseModel):
    as_of: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    years: int
    pot: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    goal: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    mix: float = Field(ge=0, le=1, allow_inf_nan=False)
    limit: float = Field(default=0.10, ge=0.01, le=0.5, allow_inf_nan=False)
    scenario: str = "none"


@app.exception_handler(RequestValidationError)
def refuse(_: Request, exc: RequestValidationError) -> JSONResponse:
    """The default handler echoes the bad value back, which fails for NaN and infinity."""
    fields = sorted({str(e["loc"][-1]) for e in exc.errors()})
    return JSONResponse({"detail": "Please check: " + ", ".join(fields)}, 422)


@app.get("/api/meta")
def meta() -> dict:
    w = service.world()
    return {"first": TEST_START[:7], "last": str(w.dates[-1].date())[:7], "years": [h // 12 for h in HORIZONS],
            "scenarios": [{"id": k, **v} for k, v in service.SCENARIOS.items()], "notice": service.NOTICE,
            "cost_bps": CFG.cost_bps, "slippage_bps": CFG.slippage_bps}


@app.post("/api/odds")
def odds(q: Question) -> dict:
    try:
        return service.answer(**q.model_dump())
    except service.RequestError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/evidence")
def evidence() -> dict:
    return service.metrics()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


app.mount("/", StaticFiles(directory=WEB), name="web")


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    service.world()
    print(f"HonestOdds is running at http://{a.host}:{a.port}")
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
