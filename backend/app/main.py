"""ASILI HAWK — FastAPI application (production-compatible)."""

from __future__ import annotations

from pathlib import Path
from hmac import compare_digest
import os

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, ORJSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.services.hawk import get_hawk_feed, get_prime, get_radar, get_stats, get_top5
from app.intelligence.journal import log_event, set_outcome, list_journal, journal_stats
from app.intelligence.auto_journal import auto_journal_tick, learning_summary, export_bundle
from app.services.live_status import get_live_status, token_to_dossier

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    default_response_class=ORJSONResponse,
)

_cors_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
_cors_wildcard = _cors_origins == ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    # allow_credentials=True with allow_origins=["*"] is invalid per the
    # CORS spec (browsers reject it) and is a wide-open default besides.
    # Only allow credentials once real origins are configured via
    # CORS_ORIGINS in the environment.
    allow_credentials=not _cors_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _require_operator(token: str | None) -> None:
    """Require a constant-time checked server-side control token."""
    expected = settings.hawk_control_token or settings.operator_api_token
    if not expected:
        raise HTTPException(status_code=503, detail="Operator write endpoints are disabled")
    if not token or not compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Invalid control token")


def require_control_token(x_hawk_control_token: str | None = Header(default=None)) -> None:
    """Protect operator write endpoints; do not enable them without a server token."""
    _require_operator(x_hawk_control_token)


def snapshot_health() -> dict[str, str | None]:
    """Expose persistence availability and durability without returning its path."""
    from app.intelligence.store import persistence_status

    return persistence_status()


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health():
    js = journal_stats()
    learn = learning_summary()
    source_status = get_live_status()
    persistence = snapshot_health()
    return {
        "status": "online",
        "name": settings.app_name,
        "version": settings.version,
        "journal_entries": js.get("entries", 0),
        "auto_open": learn.get("auto_open_now"),
        "auto_closed": learn.get("auto_closed"),
        "hit_rate": learn.get("hit_rate"),
        "mode": "paper_journal",
        "providers": {name: source_status.get(name) for name in ("pump", "dex", "gecko")},
        "last_discover_n": source_status.get("last_discover_n"),
        "last_discover_live_n": source_status.get("last_discover_live_n"),
        "last_discover_cached_n": source_status.get("last_discover_cached_n"),
        "last_discover_ts": source_status.get("last_discover_ts"),
        "scored_n": source_status.get("scored_n"),
        "rejected_n": source_status.get("rejected_n"),
        "reject_reasons": source_status.get("reject_reasons"),
        "radar_n": source_status.get("radar_n"),
        "helius_configured": bool(settings.helius_api_key),
        "telegram_configured": bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID")),
        "journal_writes_enabled": persistence.get("status") == "available",
        "journal_auto_paper_enabled": persistence.get("status") == "available",
        "operator_api_protected": bool(settings.hawk_control_token or settings.operator_api_token),
        "persistence": persistence,
    }


@app.get("/api/hawk")
async def hawk(limit: int = Query(default=25, ge=1, le=50)):
    data = await get_hawk_feed(limit=limit)
    return {"count": len(data), "results": data}


@app.get("/api/intel")
async def intel(limit: int = Query(default=25, ge=1, le=50)):
    data = await get_hawk_feed(limit=limit)
    return data


@app.get("/api/stats")
async def stats():
    return await get_stats()


@app.get("/api/prime")
async def prime(limit: int = Query(default=10, ge=1, le=25)):
    data = await get_prime(limit=limit)
    return {"count": len(data), "results": data}


@app.get("/api/dossiers")
async def dossiers(limit: int = Query(default=15, ge=1, le=40)):
    """Operator dossiers — social/narrative null until those modules exist."""
    data = await get_radar("focus")
    out = [token_to_dossier(x) for x in data[:limit]]
    return {"count": len(out), "results": out}


@app.get("/api/focus")
async def focus(limit: int = Query(default=25, ge=1, le=40)):
    """Private operator board: LOTTERY + EARLY + BREAKOUT only."""
    data = await get_radar("focus")
    return {
        "count": len(data[:limit]),
        "results": data[:limit],
        "mode": "private_operator_focus",
        "note": "Noise excluded. LOTTERY = micro only. Not financial advice.",
    }


@app.get("/api/lottery")
async def lottery(limit: int = Query(default=20, ge=1, le=40)):
    """Earliest asymmetric band — micro size only, high fail rate expected."""
    data = await get_radar("lottery")
    return {
        "count": len(data[:limit]),
        "results": data[:limit],
        "band": "LOTTERY",
        "warning": "HIGH VARIANCE — most go to zero; micro size only. Not financial advice.",
    }


@app.get("/api/breakout")
async def breakout(limit: int = Query(default=20, ge=1, le=40)):
    """Tokens >= $30k mcap ranked by path-to-$100k potential."""
    data = await get_radar("breakout")
    return {"count": len(data[:limit]), "results": data[:limit], "band": "30k_to_100k_path"}


@app.get("/api/top5")
async def top5():
    data = await get_top5()
    return {"count": len(data), "results": data}


@app.get("/api/radar/{kind}")
async def radar(kind: str):
    if kind not in ("graduation", "momentum", "risk", "early", "postgrad", "actionable", "breakout", "lottery", "ladder", "focus"):
        return ORJSONResponse({"detail": "kind must be graduation|momentum|risk|early|postgrad|actionable|breakout|lottery|ladder|focus"}, status_code=400)
    data = await get_radar(kind)
    return {"kind": kind, "count": len(data), "results": data}


_candidates = [
    Path(__file__).resolve().parent.parent.parent / "frontend" / "dist",
    Path(__file__).resolve().parent.parent / "frontend" / "dist",
    Path("/app/frontend/dist"),
]

from pydantic import BaseModel
from typing import Optional


class JournalIn(BaseModel):
    action: str
    address: str
    ticker: Optional[str] = None
    ladder: Optional[str] = None
    entry_state: Optional[str] = None
    display_score: Optional[float] = None
    convergence_score: Optional[float] = None
    reliability: Optional[float] = None
    hawk_score: Optional[float] = None
    alpha_score: Optional[float] = None
    rug_risk: Optional[float] = None
    market_cap: Optional[float] = None
    reply_count: Optional[int] = None
    age_minutes: Optional[float] = None
    breakout_score: Optional[float] = None
    lottery_score: Optional[float] = None
    size_hint: Optional[str] = None
    notes: Optional[str] = None
    convergence_label: Optional[str] = None
    pattern_summary: Optional[str] = None


class OutcomeIn(BaseModel):
    outcome: str
    exit_mcap: Optional[float] = None
    notes: Optional[str] = ""


@app.post("/api/journal")
async def journal_log(body: JournalIn, _authorized: None = Depends(require_control_token)):
    """Log skip / watch / micro_entry / small_entry for calibration."""
    return log_event(body.model_dump())


@app.post("/api/journal/{entry_id}/outcome")
async def journal_outcome(entry_id: str, body: OutcomeIn, _authorized: None = Depends(require_control_token)):
    return set_outcome(entry_id, body.outcome, body.exit_mcap, body.notes or "")


@app.get("/api/journal")
async def journal_list(limit: int = Query(default=50, ge=1, le=200)):
    rows = list_journal(limit)
    return {"count": len(rows), "results": rows}


@app.get("/api/journal/stats")
async def journal_stats_route():
    return journal_stats()


@app.get("/api/journal/learning")
async def journal_learning():
    """Auto paper-journal learning summary."""
    return learning_summary()


@app.post("/api/journal/auto-tick")
async def journal_auto_tick(_authorized: None = Depends(require_control_token)):
    """Force one auto-journal cycle against current hawk feed."""
    feed = await get_hawk_feed(limit=40)
    return await auto_journal_tick(feed, force=True)


@app.get("/api/journal/export")
async def journal_export(limit: int = Query(default=200, ge=1, le=500)):
    """Full journal + learning snapshot for backup / GitHub."""
    return export_bundle(limit)


FRONTEND_DIST = next((p for p in _candidates if p.exists()), _candidates[0])


def _serve_index():
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return ORJSONResponse(
        {
            "name": settings.app_name,
            "version": settings.version,
            "message": "ASILI HAWK API online. Frontend not built in this image.",
            "endpoints": [
                "/api/health",
                "/api/hawk",
                "/api/prime",
                "/api/top5",
                "/api/radar/{graduation|momentum|risk|early}",
                "/api/stats",
            ],
        }
    )


if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            return ORJSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return _serve_index()


@app.api_route("/", methods=["GET", "HEAD"])
async def root():
    return _serve_index()
