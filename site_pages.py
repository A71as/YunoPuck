"""
The site's HTML pages: Jinja2 templates (``templates/``) and static assets (``static/``).

Every page shares ``base.html``: navigation, the team picker (a visitor's team re-themes the site; colors from
``team_themes``), the NHL-logo disclaimer and the MoneyPuck credit. The "Our Model" page renders the summary
the pipeline writes (``YUNOPUCK_MODEL_SUMMARY``), so its numbers always come from the pipeline.
"""
import json
import logging
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import database

from team_themes import TEAM_COLORS, theme, theme_css
from teams import TEAMS

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent

templates = Jinja2Templates(directory=str(ROOT / "templates"))
router = APIRouter()


def asset(path: str) -> str:
    """URL for a file in static/ with a hash of its content, so a deploy reaches browsers that cached the old file
    (StaticFiles sends no Cache-Control). Hashed per call: a dozen small files, and edits show up without a restart."""
    import hashlib
    data = (ROOT / "static" / path).read_bytes()
    return f"/static/{path}?v={hashlib.sha256(data).hexdigest()[:10]}"


templates.env.globals["asset"] = asset


# ---- template filters --------------------------------------------------

def _season(value) -> str:
    """20252026 -> '2025-26'."""
    s = str(value)
    return f"{s[:4]}-{s[6:8]}" if len(s) == 8 else s


def _pct(value, digits: int = 1) -> str:
    return "–" if value is None else f"{value * 100:.{digits}f}%"


def _thousands(value) -> str:
    return "–" if value is None else f"{int(value):,}"


templates.env.filters.update(season=_season, season_start=lambda v: str(v)[:4], pct=_pct, thousands=_thousands)

_THEME_CSS = theme_css()
_TEAM_OPTIONS = sorted(((a, TEAMS[a]) for a in TEAM_COLORS), key=lambda t: t[1])
_CLIENT_CONFIG = {
    "teams": {a: TEAMS[a] for a in TEAM_COLORS},
    "themes": {a: {"bar": t["bar"], "accent": t["accent"], "ink": t["accent_ink"]}
               for a, t in ((a, theme(a)) for a in TEAM_COLORS)},
}


def _render(request: Request, name: str, active: str, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, name, {
        "active": active, "theme_css": _THEME_CSS, "teams": _TEAM_OPTIONS, "client_config": _CLIENT_CONFIG, **context})


def summary_path() -> Path:
    """Same rule as the pipeline: YUNOPUCK_MODEL_SUMMARY, else next to the warehouse file."""
    if os.getenv("YUNOPUCK_MODEL_SUMMARY"):
        return Path(os.environ["YUNOPUCK_MODEL_SUMMARY"])
    warehouse = Path(os.getenv("YUNOPUCK_WAREHOUSE", str(ROOT / "warehouse" / "yunopuck.duckdb")))
    return warehouse.parent / "model_summary.json"


def load_summary(db: Session = None):
    """The served table first (T4.5); the JSON file the pipeline also writes is the fallback."""
    if db is not None:
        try:
            row = db.get(database.ModelSummary, 1)
            if row is not None:
                return json.loads(row.payload)
        except (SQLAlchemyError, ValueError) as e:   # e.g. a database not migrated yet
            db.rollback()
            logger.warning(f"Model summary table unreadable, falling back to the file: {e}")
    path = summary_path()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning(f"Model summary at {path} unreadable: {e}")
        return None


def backtested_through(db: Session):
    """'Dec 2, 2026' when backtested picks (yunopuck.pipeline.BACKTEST_NOTE) count in the accuracy numbers, else None."""
    try:
        last = (db.query(func.max(database.Prediction.game_date))
                .filter(database.Prediction.analysis_text.like("Backtested%")).scalar())
    except SQLAlchemyError as e:
        db.rollback()
        logger.warning(f"Predictions table unreadable: {e}")
        return None
    if not last:
        return None
    from datetime import date
    d = date.fromisoformat(last)
    return f"{d:%b} {d.day}, {d.year}"


# ---- pages ---------------------------------------------------------------

@router.get("/", response_class=HTMLResponse)
async def predictions_page(request: Request, db: Session = Depends(database.get_db)):
    return _render(request, "index.html", "predictions", backtested_through=backtested_through(db))


@router.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request, db: Session = Depends(database.get_db)):
    return _render(request, "analytics.html", "analytics", backtested_through=backtested_through(db))


@router.get("/model", response_class=HTMLResponse)
async def model_page(request: Request, db: Session = Depends(database.get_db)):
    return _render(request, "model.html", "model", s=load_summary(db))


@router.get("/live-scores-test", response_class=HTMLResponse, include_in_schema=False)
async def live_scores_test():
    """Developer page for the live-score feed; only served when YUNOPUCK_DEV_PAGES=1."""
    if os.getenv("YUNOPUCK_DEV_PAGES") != "1":
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return (ROOT / "test_live_scores.html").read_text(encoding="utf-8")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Test page not found")


def install(app) -> None:
    app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
    app.include_router(router)
