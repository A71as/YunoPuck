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
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import database

from early_picks import AHEAD_DAYS, EARLY_PICK_TIP
from site_record import build_record, season_label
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


def _money(value) -> str:
    """8500000 -> '$8.5M', 900000 -> '$900K', None -> dash (negative space reads '-$1.2M')."""
    if value is None:
        return "–"
    sign, v = ("-" if value < 0 else ""), abs(value)
    return f"{sign}${v / 1e6:.1f}M" if v >= 1e6 else f"{sign}${v / 1e3:.0f}K"


def _num(value, digits: int = 1) -> str:
    return "–" if value is None else f"{value:,.{digits}f}"


def _signed(value, digits: int = 1) -> str:
    return "–" if value is None else f"{value:+.{digits}f}"


def _sv(value) -> str:
    """0.915 -> '.915' (save percentage the way hockey writes it)."""
    return "–" if value is None else f"{value:.3f}".lstrip("0")


templates.env.filters.update(season_label=season_label, season=_season, season_start=lambda v: str(v)[:4], pct=_pct, thousands=_thousands,
                             money=_money, num=_num, signed=_signed, sv=_sv)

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


def record_rows(db: Session) -> list:
    """Graded picks as plain dicts for site_record.build_record."""
    try:
        rows = db.query(database.Prediction).filter(database.Prediction.is_correct.isnot(None)).all()
    except SQLAlchemyError as e:
        db.rollback()
        logger.warning(f"Predictions table unreadable: {e}")
        return []
    return [{"game_date": r.game_date, "home_team": r.home_team, "away_team": r.away_team,
             "home_prob": r.home_prob, "away_prob": r.away_prob, "predicted_winner": r.predicted_winner,
             "actual_winner": r.actual_winner, "is_correct": r.is_correct,
             "backtested": (r.analysis_text or "").startswith("Backtested"),
             "actual_home_score": r.actual_home_score, "actual_away_score": r.actual_away_score} for r in rows]


def site_record(db: Session):
    from datetime import date
    return build_record(record_rows(db), today=date.today())


def first_pick_date(db: Session):
    """The earliest day that has any pick (graded record or served early/official pick), 'YYYY-MM-DD', else None.
    The Games page's calendar starts there."""
    try:
        days = [d for d in (db.query(func.min(database.Prediction.game_date)).scalar(),
                            db.query(func.min(database.ModelPrediction.game_date)).scalar()) if d]
    except SQLAlchemyError as e:
        db.rollback()
        logger.warning(f"Picks tables unreadable: {e}")
        return None
    return min(days) if days else None


# ---- pages (D27: Tonight · Record · How it works) ------------------------

@router.get("/", response_class=HTMLResponse)
async def tonight_page(request: Request, db: Session = Depends(database.get_db)):
    config = {**_CLIENT_CONFIG, "ahead_days": AHEAD_DAYS, "first_pick_date": first_pick_date(db),
              "early_pick_tip": EARLY_PICK_TIP}
    return _render(request, "index.html", "tonight", record=site_record(db), backtested_through=backtested_through(db),
                   client_config=config)


@router.get("/record", response_class=HTMLResponse)
async def record_page(request: Request, db: Session = Depends(database.get_db)):
    return _render(request, "record.html", "record", record=site_record(db), backtested_through=backtested_through(db))


@router.get("/how-it-works", response_class=HTMLResponse)
async def how_page(request: Request, db: Session = Depends(database.get_db)):
    return _render(request, "how.html", "how", s=load_summary(db), record=site_record(db))


def load_trade_block(db: Session) -> dict:
    """The Trade Block's rows from the app database (filled by yunopuck.pipeline.export_trade_block) as plain dicts.
    Tables that are missing or unreadable (not migrated yet) are an empty page, not an error."""
    try:
        players = [{c.name: getattr(r, c.name) for c in database.TradeBlockPlayer.__table__.columns}
                   for r in db.query(database.TradeBlockPlayer).all()]
        lines = [{"team": r.team, "line_type": r.line_type, "line_rank": r.line_rank, "toi_minutes": r.toi_minutes,
                  "player_ids": json.loads(r.player_ids), "player_names": json.loads(r.player_names)}
                 for r in db.query(database.TradeBlockLine).all()]
        caps = {r.season: r.cap_ceiling for r in db.query(database.TradeBlockCap).all()}
        meta = db.get(database.TradeBlockMeta, 1)
        meta = {"season": meta.season, "contracts_loaded": meta.contracts_loaded} if meta else None
    except (SQLAlchemyError, ValueError) as e:
        db.rollback()
        logger.warning(f"Trade Block tables unreadable: {e}")
        return {"players": [], "lines": [], "caps": {}, "meta": None}
    return {"players": players, "lines": lines, "caps": caps, "meta": meta}


@router.get("/trade-block", response_class=HTMLResponse)
async def trade_block_page(request: Request, team: str = "", pos: str = "ALL", db: Session = Depends(database.get_db)):
    if os.environ.get("YUNOPUCK_TRADE_BLOCK", "").lower() != "live":    # off until contract data exists (user's call)
        return _render(request, "trade_block_wip.html", "trade_block")
    from datetime import date
    from trade_block import build_trade_block
    data = build_trade_block(team=team or None, pos=pos.upper(), today=date.today(), **load_trade_block(db))
    return _render(request, "trade_block.html", "trade_block", d=data, team_name=TEAMS.get(data["team"], ""))


@router.get("/analytics", include_in_schema=False)
async def analytics_moved():
    return RedirectResponse("/record", status_code=301)


@router.get("/model", include_in_schema=False)
async def model_moved():
    return RedirectResponse("/how-it-works", status_code=301)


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
