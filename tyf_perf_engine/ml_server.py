# -*- coding: utf-8 -*-
"""
tyf_perf_engine/ml_server.py
============================
Tekil, izole ASGI ML mikroservisi (Starlette + Uvicorn, --workers 1).
127.0.0.1:8002 üzerinde TyfPredictService singleton'ını yalnızca bir kez RAM'e yükler.

Çalıştırma:
    uvicorn tyf_perf_engine.ml_server:app --host 127.0.0.1 --port 8002 --workers 1
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tyf_perf_engine.services.predict_service import TyfPredictService


@asynccontextmanager
async def lifespan(_app: Starlette):
    TyfPredictService.get_instance()
    yield


async def health(_request: Request) -> JSONResponse:
    svc = TyfPredictService.get_instance()
    return JSONResponse({"status": "ok", "athletes_loaded": len(svc._athlete_index)})


async def profile_card(request: Request) -> JSONResponse:
    athlete_id = int(request.path_params["athlete_id"])
    branch = request.query_params.get("branch") or None
    include_shap = str(request.query_params.get("shap", "1")).strip().lower() not in ("0", "false", "no")

    svc = TyfPredictService.get_instance()
    card = svc.get_athlete_profile_card(athlete_id, branch=branch, include_shap=include_shap)
    if card is None:
        return JSONResponse(
            {"error": "not_found", "message": "Sporcu için 50m (7-20 yaş) performans kaydı bulunamadı"},
            status_code=404,
        )
    return JSONResponse(card, status_code=200)


app = Starlette(
    lifespan=lifespan,
    routes=[
        Route("/health", health, methods=["GET"]),
        Route("/profile-card/{athlete_id:int}", profile_card, methods=["GET"]),
    ],
)
