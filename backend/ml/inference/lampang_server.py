"""Private local worker for the frozen Lampang model used by the demo app."""
import os
from contextlib import asynccontextmanager
from secrets import compare_digest
from threading import Lock

from fastapi import FastAPI, Header, HTTPException, Request

from ..lampang_contract import LAMPANG_CUTOFF, LampangDecision, LampangObservation
from ..training.lampang_tabicl import make_classifier
from .lampang_selective import SelectiveLampang


@asynccontextmanager
async def lifespan(app: FastAPI):
    token = os.environ.get("LAMPANG_SERVICE_TOKEN", "")
    if len(token) < 32:
        raise ValueError("Set a private Lampang service token before starting the worker")
    model = SelectiveLampang(os.environ.get("LAMPANG_DEVICE", "cuda"))
    if model.cutoff != LAMPANG_CUTOFF:
        raise ValueError("Lampang model cutoff differs from the app contract")
    model.transformer = make_classifier(model.spec, model.train, model.checkpoint, model.device)
    app.state.model, app.state.token, app.state.lock = model, token, Lock()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health():
    return {"status": "ready"}


@app.post("/predict", response_model=LampangDecision)
def predict(input: LampangObservation, request: Request, authorization: str = Header(default="")):
    if not compare_digest(authorization.encode(), f"Bearer {request.app.state.token}".encode()):
        raise HTTPException(status_code=401, detail="Worker authentication required")
    # One warmed model and one inference at a time on the local GPU.
    with request.app.state.lock:
        result = request.app.state.model.assess([{"case_id": "intake", **input.model_dump()}])[0]
    return LampangDecision(status=result["status"], level=result["esi"],
                           confidence=result["confidence"], reason=result.get("reason"))
