"""HTTP routes for the live market board. Mounted from start.py."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from live_markets import service

router = APIRouter()
_PAGE = Path(__file__).with_name("markets.html")


def attach_live_markets(app) -> None:
    app.include_router(router)


@router.get("/markets", response_class=HTMLResponse)
def markets_page():
    return HTMLResponse(_PAGE.read_text(encoding="utf-8"))


@router.get("/api/live/health")
def live_health():
    return service.health()


@router.get("/api/live/sessions")
def live_sessions():
    return service.sessions.describe()


@router.get("/api/live/overview")
def live_overview():
    return service.overview()


@router.get("/api/live/quote")
def live_quote(symbol: str = "", region: str = ""):
    try:
        return service.quote(symbol, region or None)
    except ValueError as exc:
        return {"success": False, "error": str(exc), "disclaimer": service.DISCLAIMER}


@router.get("/api/live/quotes")
def live_quotes(symbols: str = "", region: str = ""):
    try:
        return service.quotes(symbols, region or None)
    except ValueError as exc:
        return {"success": False, "error": str(exc), "quotes": [], "disclaimer": service.DISCLAIMER}


@router.get("/api/live/verdict")
def live_verdict(symbol: str = "", region: str = ""):
    try:
        return service.research(symbol, region or None)
    except ValueError as exc:
        return {"success": False, "error": str(exc), "disclaimer": service.DISCLAIMER}


@router.get("/api/live/screen")
def live_screen(market: str = "US"):
    return service.screen(market)


@router.get("/api/live/options")
def live_options(symbol: str = "AAPL", region: str = ""):
    try:
        return service.options(symbol, region or None)
    except ValueError as exc:
        return {"success": False, "error": str(exc), "disclaimer": service.DISCLAIMER}


@router.get("/api/live/ticker")
def live_ticker():
    return service.ticker_payload()


@router.get("/india", response_class=HTMLResponse)
def india_page():
    return HTMLResponse(_PAGE.with_name("india.html").read_text(encoding="utf-8"))


@router.post("/api/live/india/research")
def india_research(request: Request, symbol: str, series: str = "quote"):
    """Restricted to a verified researcher with explicit display permission."""
    import os
    from fastapi import HTTPException
    from secure_access import origin_check, require_user, throttle
    from .nse_mcp import research
    origin_check(request)
    user = require_user()
    allowed = os.getenv("CELESYS_NSE_RESEARCH_EMAIL", "").strip().casefold()
    if not allowed or user["email"].casefold() != allowed or os.getenv("CELESYS_NSE_DISPLAY_AUTHORIZED") != "true":
        raise HTTPException(403, "NSE research is not enabled for this account.")
    throttle(request)
    try:
        from fastapi.encoders import jsonable_encoder
        from fastapi.responses import JSONResponse
        return JSONResponse(jsonable_encoder(research(symbol, series)), headers={"Cache-Control": "private, no-store"})
    except Exception as exc:
        raise HTTPException(502, "No verified NSE research snapshot available.") from exc
