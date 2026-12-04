from fastapi import FastAPI, HTTPException, Depends, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from middleware import RateLimitMiddleware, rules_from_env
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Dict, Any, List, Literal
from sqlalchemy.orm import Session
import uvicorn
import json
import os
from datetime import datetime, timedelta
from api_utils import fetch_json
from logging_config import setup_logging
from nhl_rosters import RosterService, default_rosters
import site_pages
import team_view
from pick_explanation import explain_pick, place_name
from teams import canonical_name, game_date_str, team_abbrev
from local_env import load_local_env
import hashlib
import asyncio
import logging
from contextlib import asynccontextmanager

# Live scores import
from live_scores import LiveScoreService, LiveScoreUpdater

# MoneyPuck data service
from moneypuck_service import MoneyPuckService

# Game result scraper
from game_result_scraper import run_scheduler
import threading

# Database and auth imports
from database import get_db, init_db, Prediction, ModelPrediction, User, update_accuracy_stats, SessionLocal
from auth import (
    get_current_user, 
    require_current_user, 
    require_admin,  
    authenticate_user, 
    create_access_token, 
    create_user,
    ACCESS_TOKEN_EXPIRE_MINUTES
)

# Load environment variables
load_local_env()

# Structured logging: one JSON object per line (LOG_FORMAT=text for colored console output)
setup_logging(log_level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("yunopuck.app")

# Configuration
NHL_API_BASE = "https://api-web.nhle.com/v1"  # For schedules and live scores
MONEYPUCK_BASE = "https://moneypuck.com"  # For team stats and analytics

# Team names: one registry (teams.py) resolves every alias through the abbreviation
def normalize_team_name(team_name: str) -> str:
    """Any team alias ('Devils', 'NJD', 'Mammoth') -> canonical full name; unknown input unchanged"""
    return canonical_name(team_name)


def store_prediction(db: Session, home_team: str, away_team: str, game_date, result: Dict) -> Prediction:
    """Upsert a prediction keyed on (canonical home, canonical away, YYYY-MM-DD).

    The result scraper and the lock check look rows up with the same keys, so
    finished games reconcile no matter which alias the request used."""
    home, away, day = canonical_name(home_team), canonical_name(away_team), game_date_str(game_date)
    fields = dict(
        home_prob=float(result["home_prob"]),
        away_prob=float(result["away_prob"]),
        confidence=str(result["confidence"]),
        predicted_winner="home" if result["home_prob"] > result["away_prob"] else "away",
        analysis_text=result.get("analysis", ""),
    )
    row = db.query(Prediction).filter(
        Prediction.home_team == home, Prediction.away_team == away, Prediction.game_date == day
    ).first()
    if row:
        for key, value in fields.items():
            setattr(row, key, value)
    else:
        row = Prediction(home_team=home, away_team=away, game_date=day, user_id=None, **fields)
        db.add(row)
    db.commit()
    return row


# Simple in-memory cache with TTL
class PredictionCache:
    def __init__(self, ttl_hours=6):
        self.cache = {}
        self.ttl = timedelta(hours=ttl_hours)
    
    def _get_key(self, home_team: str, away_team: str, date: str) -> str:
        """Generate cache key from matchup details"""
        data = f"{home_team}_{away_team}_{date}"
        return hashlib.md5(data.encode()).hexdigest()
    
    def get(self, home_team: str, away_team: str, date: str) -> Optional[Dict]:
        """Get cached prediction if not expired"""
        key = self._get_key(home_team, away_team, date)
        if key in self.cache:
            entry = self.cache[key]
            if datetime.now() - entry['timestamp'] < self.ttl:
                return entry['data']
            else:
                # Remove expired entry
                del self.cache[key]
        return None
    
    def set(self, home_team: str, away_team: str, date: str, data: Dict):
        """Store prediction in cache"""
        key = self._get_key(home_team, away_team, date)
        self.cache[key] = {
            'data': data,
            'timestamp': datetime.now()
        }
    
    def clear_old_entries(self):
        """Remove expired cache entries"""
        now = datetime.now()
        expired_keys = [
            key for key, entry in self.cache.items()
            if now - entry['timestamp'] >= self.ttl
        ]
        for key in expired_keys:
            del self.cache[key]

# Initialize cache (6 hour TTL - predictions valid for same day)
prediction_cache = PredictionCache(ttl_hours=6)

# Initialize live score services
live_score_service = LiveScoreService()
live_score_updater = None  # Will be initialized at startup

# WebSocket connection manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        # Iterate over a copy: disconnected clients are removed from the list inside the loop
        for connection in list(self.active_connections):
            try:
                await connection.send_json(message)
            except Exception:
                self.active_connections.remove(connection)

manager = ConnectionManager()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start the live score updater and the daily result scraper; stop the updater on shutdown."""
    global live_score_updater

    init_db()   # create missing tables and add columns new code expects, so an older database keeps working

    logger.info("🚀 Starting live score updater...")
    live_score_updater = LiveScoreUpdater(live_score_service, manager)
    asyncio.create_task(live_score_updater.start_monitoring())

    logger.info("📅 Starting daily result scraper scheduler...")
    threading.Thread(target=run_scheduler, daemon=True).start()
    logger.info("✅ Daily scraper will run automatically at 2:00 AM every day")

    yield

    if live_score_updater:
        logger.info("🛑 Stopping live score updater...")
        await live_score_updater.stop_monitoring()


# Create FastAPI app
app = FastAPI(
    title="NHL Daily Predictions powered by MoneyPuck",
    description="AI-powered NHL game predictions with advanced analytics from MoneyPuck.com",
    version="3.0.0",
    lifespan=lifespan,
)

# Per-client rate limits on /api/analyze and login/register (T0.2i). Added before CORS so CORS wraps it
# and 429 responses still carry CORS headers. The client address behind nginx comes from uvicorn's proxy headers
# (FORWARDED_ALLOW_IPS; see the uvicorn.run call below).
app.add_middleware(RateLimitMiddleware, rules=rules_from_env())

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class MatchupRequest(BaseModel):
    home_team: str
    away_team: str
    game_date: Optional[str] = None

GAME_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}(T[0-9:.]+(Z|[+-]\d{2}:\d{2})?)?$"


class GameRef(BaseModel):
    """Identifies one stored prediction. Any team alias works ('Devils', 'NJD')."""
    home_team: str = Field(..., min_length=2, max_length=60)
    away_team: str = Field(..., min_length=2, max_length=60)
    game_date: str = Field(..., pattern=GAME_DATE_PATTERN)


class ResultUpdate(GameRef):
    winner: Literal["home", "away"]


class UserRegister(BaseModel):
    username: str
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    username: Optional[str] = None

class NHLDataFetcher:
    """Fetch NHL data from NHL API (schedules) and MoneyPuck (stats/analytics)"""
    
    def __init__(self, rosters: Optional[RosterService] = None):
        self.base_url = NHL_API_BASE
        self.moneypuck = MoneyPuckService()
        self.rosters = rosters or default_rosters
        # HTTP goes through api_utils.fetch_json (retry/backoff, shared User-Agent)
        # Team names/abbreviations: teams.py
    
    def get_todays_games(self) -> list:
        """Fetch today's NHL games from NHL Stats API"""
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            
            # Try NHL official API first
            logger.debug(f"🔍 Fetching games from NHL API for {today}")
            url = f"{self.base_url}/score/{today}"
            
            data = fetch_json(url, timeout=10)
            
            logger.debug(f"📊 NHL API Response keys: {data.keys() if data else 'None'}")
            
            games = []
            game_list = data.get("games", [])
            
            logger.info(f"📅 Found {len(game_list)} games")
            
            for game in game_list:
                away_team = game.get("awayTeam", {})
                home_team = game.get("homeTeam", {})
                
                # Get full team names (e.g., "Vancouver Canucks" not just "Canucks")
                home_full_name = home_team.get("commonName", {}).get("default", "") or home_team.get("placeName", {}).get("default", "") + " " + home_team.get("name", {}).get("default", "")
                away_full_name = away_team.get("commonName", {}).get("default", "") or away_team.get("placeName", {}).get("default", "") + " " + away_team.get("name", {}).get("default", "")
                
                game_data = {
                    "home_team": home_full_name.strip(),
                    "away_team": away_full_name.strip(),
                    "time": game.get("startTimeUTC", "TBD"),
                    "date": today,
                    "event_id": str(game.get("id", "")),
                    "game_state": game.get("gameState", ""),
                    "home_abbrev": home_team.get("abbrev", ""),
                    "away_abbrev": away_team.get("abbrev", "")
                }
                
                logger.debug(f"🏒 Game: {game_data['away_team']} @ {game_data['home_team']} ({game_data['game_state']})")
                games.append(game_data)
            
            logger.info(f"✅ Returning {len(games)} NHL games")
            return games
            
        except Exception as e:
            logger.exception(f"❌ Error fetching today's games from NHL API: {e}")
            
            # Fallback to TheSportsDB
            logger.info("🔄 Trying TheSportsDB as fallback...")
            try:
                today = datetime.now().strftime("%Y-%m-%d")
                url = f"{self.sportsdb_url}/eventsday.php?d={today}&l=4380"
                
                logger.debug(f"🔍 Fetching games from: {url}")
                data = fetch_json(url, timeout=10)
                
                logger.debug(f"📊 TheSportsDB Response: {data}")
                
                games = []
                events = data.get("events", [])
                
                logger.info(f"📅 Found {len(events) if events else 0} events")
                
                if events:
                    for event in events:
                        # Only include NHL games
                        if event.get("strLeague") == "NHL":
                            game = {
                                "home_team": event.get("strHomeTeam", ""),
                                "away_team": event.get("strAwayTeam", ""),
                                "time": event.get("strTime", "TBD"),
                                "date": event.get("dateEvent", today),
                                "event_id": event.get("idEvent", "")
                            }
                            logger.debug(f"🏒 Game: {game['away_team']} @ {game['home_team']} at {game['time']}")
                            games.append(game)
                
                logger.info(f"✅ Returning {len(games)} NHL games from TheSportsDB")
                return games
            except Exception as e2:
                logger.error(f"❌ TheSportsDB also failed: {e2}")
                return []
    
    def get_team_abbrev(self, team_name: str) -> str:
        """Get team abbreviation from any team alias"""
        return team_abbrev(team_name) or team_name[:3].upper()
    
    def get_team_stats(self, team_name: str) -> Dict[str, Any]:
        """Get current season team statistics from MoneyPuck (enhanced analytics)"""
        try:
            # Use MoneyPuck for comprehensive team stats with advanced analytics
            stats = self.moneypuck.get_team_stats(team_name)
            
            if stats:
                return stats
            
            # Fallback to default stats
            return {"team_name": team_name, "error": "Team not found"}
            
        except Exception as e:
            logger.error(f"Error fetching team stats from MoneyPuck: {e}")
            return {"team_name": team_name, "error": str(e)}
    
    def get_team_roster_summary(self, team_abbrev: str) -> Dict[str, Any]:
        """Key players from NHL club stats: forwards/defense by points, goalies by starts.
        Returns empty lists with source 'unavailable' if the NHL API fails (no placeholders)."""
        return self.rosters.get_summary(team_abbrev)


def _or_unavailable(value) -> str:
    return "unavailable" if value is None else str(value)


def _record_line(stats: Dict) -> str:
    """'W-L-OTL (P pts)' from official standings, or 'unavailable' (never estimated)."""
    if any(stats.get(k) is None for k in ("wins", "losses", "ot_losses", "points")):
        return "unavailable"
    return f"{stats['wins']}-{stats['losses']}-{stats['ot_losses']} ({stats['points']} pts)"


def heuristic_probabilities(home_stats: Dict, away_stats: Dict) -> tuple:
    """Fallback win probabilities (home %, away %) from point %, goal differential,
    last-10 form and home ice. Missing record fields count as neutral (0.5)."""

    def last10_winpct(s):
        try:
            wins, losses, ot = (float(x) for x in str(s.get("last_10")).split("-"))
            return wins / max(1.0, wins + losses + ot)
        except (TypeError, ValueError):
            return 0.5

    def score(s):
        pct = s.get("point_pct")
        pct = 0.5 if pct is None else float(pct)                    # 0..1
        gd = float(s.get("goal_diff") or 0)
        gp = max(1.0, float(s.get("games_played") or 1))
        gd_norm = 0.5 + 0.5 * max(-1.0, min(1.0, gd / max(10.0, gp)))  # 0..1
        return 0.6 * pct + 0.25 * gd_norm + 0.15 * last10_winpct(s)

    home_score = score(home_stats) + 0.05  # home-ice advantage
    away_score = score(away_stats)
    total = max(1e-6, home_score + away_score)
    h_prob = int(round(home_score * 100 / total))
    return h_prob, 100 - h_prob


class MatchupAnalyzer:
    """Builds the narrative prompt for a matchup (planned Claude Haiku previews, T5.5).
    Win probabilities never come from text: they come from the trained YunoPuck model (model_predictions)."""

    def __init__(self):
        self.fetcher = NHLDataFetcher()

    def _build_analysis_prompt(self, home_stats: Dict, away_stats: Dict, home_roster: Dict, away_roster: Dict, game_date: Optional[str]) -> str:
        """Build prompt for AI analysis"""
        
        # Format player lists
        no_players = "unavailable (roster data could not be loaded; do not name any players)"
        no_goalies = "unavailable (do not name a goalie)"
        home_forwards_str = ", ".join(home_roster.get("top_forwards", [])[:3]) or no_players
        away_forwards_str = ", ".join(away_roster.get("top_forwards", [])[:3]) or no_players

        home_goalies_str = ", ".join(home_roster.get("goalies", [])[:2]) or no_goalies
        away_goalies_str = ", ".join(away_roster.get("goalies", [])[:2]) or no_goalies
        
        return f"""You are an expert NHL analyst using MoneyPuck's advanced analytics. Analyze the matchup below and provide:

1) WIN PROBABILITY section with exact lines:
Home Team: XX%
Away Team: YY%

2) ANALYSIS section in NHL reporter style: start with a 1–2 sentence lede like a game preview. Then provide 3–5 concise, data-driven bullets. Do NOT restate percentages or confidence here. Focus on:
- Current form and last-10 trends
- Goal differential, actual goals vs expected goals (xGoals) from MoneyPuck
- Home vs road splits relevant to this matchup
- Advanced metrics: Corsi%, Fenwick%, shooting%, save%
- Power play and penalty kill efficiency
- Style/tempo implications derived from stats

Also within ANALYSIS include these subsections with bold headings:

**Projected Impact Players**: Use only the player names listed below (each team's top forwards by points this season, from NHL club stats). If a list says unavailable, do not name players for that team:
- Home top forwards: {home_forwards_str}
- Away top forwards: {away_forwards_str}
Pick 1-2 players from each list and explain why they'll impact the game (e.g., scoring threats, defensive roles, hot streaks).

**Projected Starting Goalies**: Use only the goalie names listed below (ordered by games started). If a list says unavailable, do not name a goalie for that team:
- Home goalies available: {home_goalies_str}
- Away goalies available: {away_goalies_str}
Select ONE goalie from each list as the projected starter and state "(projected starter based on roster)".
Note: Confirm with pregame reports for official starters.

**Injuries/Notes**: Only mention if widely known and non-speculative; otherwise say "No notable injuries confirmed as of today." Do NOT make up injuries.

The ANALYSIS section must NOT restate percentages or confidence.

3) CONFIDENCE as X/10

At the very end, output a single line starting with:
JSON: {{"home_prob": XX, "away_prob": YY, "confidence": X}}

Use integers for percentages. Ensure XX + YY = 100.

HOME: {home_stats['team_name']}
Record: {_record_line(home_stats)}
Home Record: {_or_unavailable(home_stats.get('home_record'))}
Goals: {home_stats['goals_for']} for, {home_stats['goals_against']} against
Expected Goals (MoneyPuck): {home_stats.get('xGoalsFor', 'N/A')} xGF, {home_stats.get('xGoalsAgainst', 'N/A')} xGA
Corsi For %: {home_stats.get('corsiFor', 'N/A')}%
Shooting %: {home_stats.get('shooting_pct', 'N/A')}% | Save %: {home_stats.get('save_pct', 'N/A')}%
Power Play: {home_stats.get('pp_pct', 'N/A')}% | Penalty Kill: {home_stats.get('pk_pct', 'N/A')}%
Last 10: {_or_unavailable(home_stats.get('last_10'))}
Streak: {_or_unavailable(home_stats.get('streak'))}

AWAY: {away_stats['team_name']}
Record: {_record_line(away_stats)}
Road Record: {_or_unavailable(away_stats.get('road_record'))}
Goals: {away_stats['goals_for']} for, {away_stats['goals_against']} against
Expected Goals (MoneyPuck): {away_stats.get('xGoalsFor', 'N/A')} xGF, {away_stats.get('xGoalsAgainst', 'N/A')} xGA
Corsi For %: {away_stats.get('corsiFor', 'N/A')}%
Shooting %: {away_stats.get('shooting_pct', 'N/A')}% | Save %: {away_stats.get('save_pct', 'N/A')}%
Power Play: {away_stats.get('pp_pct', 'N/A')}% | Penalty Kill: {away_stats.get('pk_pct', 'N/A')}%
Last 10: {_or_unavailable(away_stats.get('last_10'))}
Streak: {_or_unavailable(away_stats.get('streak'))}

Data sources: NHL standings (records, last 10, streak, home/road), MoneyPuck.com (advanced analytics)"""


# HTML pages (/, /analytics, /model) and /static live in site_pages.py
site_pages.install(app)


@app.get("/api/games/{date}")
async def get_games_by_date(date: str):
    """Get NHL games for a specific date (YYYY-MM-DD format)"""
    try:
        fetcher = NHLDataFetcher()
        
        # Validate date format
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
        
        # Fetch games for specific date
        url = f"{fetcher.base_url}/score/{date}"
        data = fetch_json(url, timeout=10)
        
        games = []
        game_list = data.get("games", [])
        
        for game in game_list:
            away_team = game.get("awayTeam", {})
            home_team = game.get("homeTeam", {})
            
            games.append({
                "home_team": home_team.get("name", {}).get("default", ""),
                "away_team": away_team.get("name", {}).get("default", ""),
                "time": game.get("startTimeUTC", "TBD"),
                "date": date,
                "event_id": str(game.get("id", "")),
                "game_state": game.get("gameState", ""),
                "home_abbrev": home_team.get("abbrev", ""),
                "away_abbrev": away_team.get("abbrev", ""),
                "home_score": home_team.get("score"),
                "away_score": away_team.get("score"),
                "venue": (game.get("venue") or {}).get("default", "")
            })
        
        return {
            "success": True,
            "date": date,
            "games": games,
            "count": len(games)
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch games for {date}: {str(e)}"
        )

schedule_cache = team_view.ScheduleCache()


def _team_or_400(abbrev: str) -> str:
    team = team_view.active_team(abbrev)
    if team is None:
        raise HTTPException(status_code=400, detail=f"Unknown team '{abbrev}'. Use a three-letter code such as NJD.")
    return team


@app.get("/api/teams/{abbrev}/next-game")
def get_team_next_game(abbrev: str, after: Optional[str] = None):
    """A team's next regular-season or playoff game after a date (default: today, UTC), for the Tonight page's team
    view. The club schedule is fetched through the polite client and cached per team for a few hours."""
    team = _team_or_400(abbrev)
    if after is None:
        after_day = datetime.utcnow().date()
    else:
        after_day = team_view.valid_date(after)
        if after_day is None:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
    try:
        schedule = schedule_cache.get_or_fetch(
            team, lambda: fetch_json(f"{NHL_API_BASE}/club-schedule-season/{team}/now", timeout=10))
    except Exception as e:
        logger.warning(f"Club schedule for {team} unavailable: {e}")
        raise HTTPException(status_code=502, detail=f"Couldn't load the {team} schedule from the NHL. Try again shortly.")
    return {"success": True, "team": team, "after": after_day.isoformat(),
            "next_game": team_view.next_game(schedule, team, after_day)}


@app.get("/api/teams/{abbrev}/season")
def get_team_season(abbrev: str, db: Session = Depends(get_db)):
    """Season analytics for one team: top skaters by Game Score (with on-ice xG +/- per 60), goalies and team stats,
    read from the app database tables the daily pipeline fills (trade_block_players, team_season_stats)."""
    team = _team_or_400(abbrev)
    from database import TradeBlockPlayer, TeamSeasonStats
    from sqlalchemy.exc import SQLAlchemyError
    try:
        cols = TradeBlockPlayer.__table__.columns
        players = [{c.name: getattr(r, c.name) for c in cols}
                   for r in db.query(TradeBlockPlayer).filter(TradeBlockPlayer.team == team).all()]
        row = db.get(TeamSeasonStats, team)
        stats = {c.name: getattr(row, c.name) for c in TeamSeasonStats.__table__.columns} if row else None
    except SQLAlchemyError as e:
        db.rollback()
        logger.warning(f"Team season tables unreadable: {e}")
        players, stats = [], None
    return {"success": True, **team_view.build_team_season(team, players, stats)}


@app.get("/api/todays-games")
async def get_todays_games():
    """Get today's NHL games schedule"""
    try:
        fetcher = NHLDataFetcher()
        games = fetcher.get_todays_games()
        return {
            "success": True,
            "date": datetime.now().strftime("%Y-%m-%d"),
            "games": games,
            "count": len(games)
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch today's games: {str(e)}"
        )

def _load_json(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    """A stored JSON column as a dict; None when it is empty or damaged (the explanation then falls back)."""
    try:
        value = json.loads(raw) if raw else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def explain_prediction(home_team: str, away_team: str, home_prob: int, features: Dict[str, Any],
                       context: Optional[Dict[str, Any]] = None) -> str:
    """Why this pick: a lead sentence and a few labeled bullets (see pick_explanation). The win probability is
    already on the card, so it is not repeated here."""
    text = explain_pick(home_team, away_team, features, context, home_prob=home_prob)
    if text:
        return text
    pick, chance = (home_team, home_prob) if home_prob >= 50 else (away_team, 100 - home_prob)
    return f"{place_name(pick)} is the model's pick at {chance}%. The detailed factors were not stored for this game."


@app.post("/api/analyze")
async def analyze_matchup(request: dict):
    """Serve the trained YunoPuck model's pre-game win probability for a game.

    Predictions are made each morning by the pipeline (forecast step) and exported to model_predictions;
    this endpoint looks the game up by NHL game id, or by date and team names."""
    home_team = normalize_team_name(request.get("home_team", ""))
    away_team = normalize_team_name(request.get("away_team", ""))
    game_date = game_date_str(request.get("game_date") or datetime.now().strftime("%Y-%m-%d"))
    game_id = int(request.get("game_id") or 0)

    # Check if predictions are locked for this game
    try:
        for lock in await live_score_service.check_prediction_locks():
            if (lock.get("home_team") == home_team and lock.get("away_team") == away_team
                    and lock.get("is_locked", False)):
                raise HTTPException(status_code=423, detail=f"Predictions are locked for {away_team} @ {home_team}. "
                                                            "Game has started or is in progress.")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"⚠️ Warning: Could not check prediction locks: {e}")

    cached_result = prediction_cache.get(home_team, away_team, game_date)
    if cached_result:
        return cached_result

    db = SessionLocal()
    try:
        row = db.get(ModelPrediction, game_id) if game_id else None
        if row is None:
            row = db.query(ModelPrediction).filter(
                ModelPrediction.game_date == game_date,
                ModelPrediction.home_team == home_team,
                ModelPrediction.away_team == away_team,
            ).first()
        if row is None:
            raise HTTPException(status_code=404, detail=(
                f"No YunoPuck prediction for {away_team} @ {home_team} on {game_date} yet. "
                "The model predicts each day's games every morning (10:00 UTC)."))

        home_prob = int(round(row.home_win_prob * 100))
        away_prob = 100 - home_prob
        confidence = max(1, min(10, 1 + round(abs(row.home_win_prob - 0.5) * 18)))
        features = json.loads(row.features) if row.features else {}
        text = explain_prediction(row.home_team, row.away_team, home_prob, features, _load_json(row.context))
        result = {
            "success": True, "game_id": row.game_id, "game_date": row.game_date,
            "home_team": row.home_team, "away_team": row.away_team,
            "home_prob": home_prob, "away_prob": away_prob, "confidence": confidence,
            "analysis_text": text, "analysis": text,
            "source": "yunopuck-model", "model_version": row.model_version, "features": features,
        }
        if row.provisional:
            # An early pick is read-only: it is never recorded for grading and never cached as a settled result,
            # because the official game-day pick replaces it.
            result.update(provisional=True, is_locked=False, game_status=None,
                          live_home_score=None, live_away_score=None)
            return result
        # record it for accuracy tracking (reconciled with the final score by the result scraper)
        stored = store_prediction(db, row.home_team, row.away_team, row.game_date,
                                  {"home_prob": home_prob, "away_prob": away_prob, "confidence": confidence,
                                   "analysis": text})
        result.update(is_locked=stored.is_locked, game_status=stored.game_status,
                      live_home_score=stored.live_home_score, live_away_score=stored.live_away_score,
                      provisional=False)
    finally:
        db.close()

    prediction_cache.set(home_team, away_team, game_date, result)
    return result


def _pick(game_id, home_team: str, away_team: str, home_prob: int, analysis: str) -> Dict[str, Any]:
    return {"game_id": game_id, "home_team": home_team, "away_team": away_team,
            "home_abbrev": team_abbrev(home_team), "away_abbrev": team_abbrev(away_team),
            "home_prob": home_prob, "away_prob": 100 - home_prob, "analysis": analysis,
            "is_locked": False, "game_status": None, "live_home_score": None, "live_away_score": None, "result": None,
            "provisional": False}


@app.get("/api/picks/{date}")
async def picks_for_date(date: str, db: Session = Depends(get_db)):
    """Every pick for one day in one read-only request, so the Tonight page shows them on load (D27).

    Pre-game, the model's latest pick (model_predictions) is shown. Once a pick is recorded and locked or graded
    (the app's predictions table, which the pipeline syncs and never rewrites), that recorded pick is the one shown:
    it is the one that counts. Days before the live forecast started have only recorded (backtested) picks.
    Unlike /api/analyze this never writes, and a started game still shows its pick."""
    day = game_date_str(date)
    picks: Dict[tuple, Dict[str, Any]] = {}
    for row in db.query(ModelPrediction).filter(ModelPrediction.game_date == day).all():
        home_prob = int(round(row.home_win_prob * 100))
        features = json.loads(row.features) if row.features else {}
        picks[(team_abbrev(row.home_team), team_abbrev(row.away_team))] = _pick(
            row.game_id, row.home_team, row.away_team, home_prob,
            explain_prediction(row.home_team, row.away_team, home_prob, features, _load_json(row.context)))
        picks[(team_abbrev(row.home_team), team_abbrev(row.away_team))]["provisional"] = bool(row.provisional)
    for rec in db.query(Prediction).filter(Prediction.game_date == day).all():
        key = (team_abbrev(rec.home_team), team_abbrev(rec.away_team))
        settled = rec.is_locked or rec.is_correct is not None
        pick = picks.get(key)
        if pick is None or settled:
            game_id = int(rec.game_id) if rec.game_id and str(rec.game_id).isdigit() else (pick or {}).get("game_id")
            analysis = (pick or {}).get("analysis") or rec.analysis_text or ""
            pick = picks[key] = _pick(game_id, rec.home_team, rec.away_team, int(round(rec.home_prob)), analysis)
        if settled:
            pick["provisional"] = False     # a recorded pick is the one that counts, whatever the served row says
        pick.update(is_locked=bool(rec.is_locked), game_status=rec.game_status,
                    live_home_score=rec.live_home_score, live_away_score=rec.live_away_score)
        if rec.is_correct is not None:
            pick["result"] = {"correct": bool(rec.is_correct), "winner": rec.actual_winner,
                              "home_score": rec.actual_home_score, "away_score": rec.actual_away_score}
    return {"success": True, "date": day, "picks": list(picks.values())}


@app.get("/api/accuracy")
async def get_accuracy_stats(db: Session = Depends(get_db)):
    """Get comprehensive prediction accuracy statistics from database"""
    try:
        # Get or create overall stats record
        from database import get_or_create_overall_stats
        stats = get_or_create_overall_stats(db)
        
        # Recalculate stats to ensure they're current
        update_accuracy_stats(db)
        db.refresh(stats)
        
        # Calculate accuracy percentages from available fields
        last_7_days_accuracy = round(
            (stats.last_7_days_correct / stats.last_7_days_total * 100) 
            if stats.last_7_days_total > 0 else 0, 1
        )
        last_30_days_accuracy = round(
            (stats.last_30_days_correct / stats.last_30_days_total * 100) 
            if stats.last_30_days_total > 0 else 0, 1
        )
        
        # Confidence-based accuracy
        high_conf_accuracy = round(
            (stats.high_confidence_correct / stats.high_confidence_total * 100)
            if stats.high_confidence_total > 0 else 0, 1
        )
        med_conf_accuracy = round(
            (stats.medium_confidence_correct / stats.medium_confidence_total * 100)
            if stats.medium_confidence_total > 0 else 0, 1
        )
        low_conf_accuracy = round(
            (stats.low_confidence_correct / stats.low_confidence_total * 100)
            if stats.low_confidence_total > 0 else 0, 1
        )
        
        # Parse team stats
        import json
        best_teams = json.loads(stats.best_teams) if stats.best_teams else []
        worst_teams = json.loads(stats.worst_teams) if stats.worst_teams else []
        
        # Get locked predictions count
        locked_count = db.query(Prediction).filter(Prediction.is_locked.is_(True)).count()
        pending_count = db.query(Prediction).filter(
            Prediction.is_correct.is_(None),
            Prediction.is_locked.is_(False)
        ).count()
        
        return {
            "success": True,
            "overall": {
                "total_predictions": stats.total_predictions,
                "correct_predictions": stats.correct_predictions,
                "accuracy_percentage": round(stats.accuracy_percentage, 1),
                "locked_predictions": locked_count,
                "pending_results": pending_count
            },
            "time_based": {
                "last_7_days": {
                    "accuracy": last_7_days_accuracy,
                    "total": stats.last_7_days_total,
                    "correct": stats.last_7_days_correct
                },
                "last_30_days": {
                    "accuracy": last_30_days_accuracy,
                    "total": stats.last_30_days_total,
                    "correct": stats.last_30_days_correct
                }
            },
            "confidence_based": {
                "high": {
                    "accuracy": high_conf_accuracy,
                    "total": stats.high_confidence_total,
                    "correct": stats.high_confidence_correct,
                    "label": "8-10 Confidence"
                },
                "medium": {
                    "accuracy": med_conf_accuracy,
                    "total": stats.medium_confidence_total,
                    "correct": stats.medium_confidence_correct,
                    "label": "5-7 Confidence"
                },
                "low": {
                    "accuracy": low_conf_accuracy,
                    "total": stats.low_confidence_total,
                    "correct": stats.low_confidence_correct,
                    "label": "1-4 Confidence"
                }
            },
            "team_performance": {
                "best_teams": best_teams,
                "worst_teams": worst_teams
            },
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve accuracy stats: {str(e)}"
        )

@app.post("/api/update-result")
async def update_game_result(body: ResultUpdate, db: Session = Depends(get_db),
                             admin: User = Depends(require_admin)):
    """Update prediction with actual game result (admin only)"""
    try:
        home_team, away_team, game_date, winner = body.home_team, body.away_team, body.game_date, body.winner
                
        # Same keys as store_prediction: canonical names, YYYY-MM-DD
        home_team, away_team = canonical_name(home_team), canonical_name(away_team)
        game_date_obj = game_date_str(game_date)
        
        # Find prediction
        prediction = db.query(Prediction).filter(
            Prediction.home_team == home_team,
            Prediction.away_team == away_team,
            Prediction.game_date == game_date_obj
        ).first()
        
        if not prediction:
            raise HTTPException(status_code=404, detail="Prediction not found")
        
        # Update result
        prediction.actual_winner = winner
        prediction.is_correct = (prediction.predicted_winner == winner)
        
        db.commit()
        
        # Update accuracy stats
        update_accuracy_stats(db)
        
        return {
            "success": True,
            "prediction": {
                "home_team": prediction.home_team,
                "away_team": prediction.away_team,
                "game_date": prediction.game_date,
                "predicted_winner": prediction.predicted_winner,
                "actual_winner": prediction.actual_winner,
                "is_correct": prediction.is_correct
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to update result: {str(e)}"
        )

@app.post("/api/predictions/lock")
async def lock_prediction(body: GameRef, db: Session = Depends(get_db),
                          admin: User = Depends(require_admin)):
    """Manually lock a prediction to prevent modifications (admin only)"""
    try:
        home_team, away_team, game_date = body.home_team, body.away_team, body.game_date
                
        # Same keys as store_prediction: canonical names, YYYY-MM-DD
        home_team, away_team = canonical_name(home_team), canonical_name(away_team)
        game_date_obj = game_date_str(game_date)
        
        # Find prediction
        prediction = db.query(Prediction).filter(
            Prediction.home_team == home_team,
            Prediction.away_team == away_team,
            Prediction.game_date == game_date_obj
        ).first()
        
        if not prediction:
            raise HTTPException(status_code=404, detail="Prediction not found")
        
        if prediction.is_locked:
            return {
                "success": True,
                "message": "Prediction was already locked",
                "prediction": {
                    "home_team": prediction.home_team,
                    "away_team": prediction.away_team,
                    "game_date": prediction.game_date,
                    "is_locked": prediction.is_locked
                }
            }
        
        # Lock the prediction
        prediction.is_locked = True
        db.commit()
        
        return {
            "success": True,
            "message": "Prediction locked successfully",
            "prediction": {
                "home_team": prediction.home_team,
                "away_team": prediction.away_team,
                "game_date": prediction.game_date,
                "is_locked": prediction.is_locked
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to lock prediction: {str(e)}"
        )

# ============================================================================
# AUTHENTICATION ENDPOINTS
# ============================================================================

@app.post("/api/auth/register", response_model=Token)
async def register(user_data: UserRegister, db: Session = Depends(get_db)):
    """Register a new user account"""
    try:
        user = create_user(db, user_data.username, user_data.email, user_data.password)
        
        # Create access token
        access_token = create_access_token(data={"sub": user.username})
        
        return {"access_token": access_token, "token_type": "bearer"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Registration failed: {str(e)}"
        )

@app.post("/api/auth/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Login and receive JWT token"""
    user = authenticate_user(db, form_data.username, form_data.password)
    
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # Create access token
    access_token = create_access_token(
        data={"sub": user.username},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    
    return {"access_token": access_token, "token_type": "bearer"}

@app.get("/api/auth/me")
async def get_current_user_info(current_user: User = Depends(require_current_user)):
    """Get current user information"""
    return {
        "username": current_user.username,
        "email": current_user.email,
        "is_premium": current_user.is_premium,
        "created_at": current_user.created_at.isoformat()
    }

# ============================================================================
# ANALYTICS ENDPOINTS
# ============================================================================

@app.get("/api/analytics/accuracy-trends")
async def get_accuracy_trends_endpoint(
    days: int = 30, 
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """Get accuracy trends over time"""
    try:
        from analytics import get_accuracy_trends
        user_id = current_user.id if current_user else None
        data = get_accuracy_trends(db, days=days, user_id=user_id)
        return {"success": True, **data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/analytics/confidence-analysis")
async def get_confidence_analysis_endpoint(
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """Get accuracy by confidence level"""
    try:
        from analytics import get_confidence_analysis
        user_id = current_user.id if current_user else None
        data = get_confidence_analysis(db, user_id=user_id)
        return {"success": True, **data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/analytics/team-performance")
async def get_team_performance_endpoint(
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """Get team-specific prediction performance"""
    try:
        from analytics import get_team_performance
        user_id = current_user.id if current_user else None
        data = get_team_performance(db, user_id=user_id, limit=limit)
        return {"success": True, **data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/analytics/streaks")
async def get_prediction_streaks_endpoint(
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """Get current and longest prediction streaks"""
    try:
        from analytics import get_prediction_streaks
        user_id = current_user.id if current_user else None
        data = get_prediction_streaks(db, user_id=user_id)
        return {"success": True, **data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/analytics/home-away")
async def get_home_away_analysis_endpoint(
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user)
):
    """Get home vs away prediction analysis"""
    try:
        from analytics import get_home_away_analysis
        user_id = current_user.id if current_user else None
        data = get_home_away_analysis(db, user_id=user_id)
        return {"success": True, **data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# ADMIN/UTILITY ENDPOINTS
# ============================================================================

@app.post("/api/admin/scrape-results")
async def trigger_result_scrape(days_back: int = Query(1, ge=1, le=14), admin: User = Depends(require_admin)):
    """Manually trigger game result scraping (admin only; at most 14 days, one NHL API request per day)"""
    try:
        from game_result_scraper import NHLResultScraper
        
        scraper = NHLResultScraper()
        stats = scraper.scrape_recent_games(days_back=days_back)
        
        return {
            "success": True,
            "message": f"Scraped last {days_back} days",
            "stats": stats,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Scraping failed: {str(e)}"
        )

@app.get("/api/admin/unresolved-predictions")
async def get_unresolved_predictions(days_back: int = Query(7, ge=1, le=60), admin: User = Depends(require_admin)):
    """Get predictions that haven't been updated with results yet"""
    try:
        from game_result_scraper import NHLResultScraper
        
        scraper = NHLResultScraper()
        unresolved = scraper.get_unresolved_predictions(days_back=days_back)
        
        return {
            "success": True,
            "count": len(unresolved),
            "predictions": unresolved,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get unresolved predictions: {str(e)}"
        )

# Live Scores WebSocket endpoint
@app.websocket("/ws/live-scores")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time live score updates"""
    await manager.connect(websocket)
    try:
        while True:
            # Keep connection alive and listen for client messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# Live Scores REST endpoints
@app.get("/api/live-scores")
async def get_live_scores():
    """Get current live scores for all active games"""
    try:
        live_scores = await live_score_service.get_live_scores()
        return {
            "success": True,
            "live_scores": live_scores,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch live scores: {str(e)}"
        )

@app.get("/api/live-scores/{game_id}")
async def get_game_live_score(game_id: str):
    """Get live score for a specific game"""
    try:
        game_summary = await live_score_service.get_game_summary(game_id)
        if not game_summary:
            raise HTTPException(
                status_code=404,
                detail=f"Game {game_id} not found or not active"
            )
        
        return {
            "success": True,
            "game": game_summary,
            "timestamp": datetime.now().isoformat()
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch game {game_id}: {str(e)}"
        )

@app.post("/api/live-scores/refresh")
async def refresh_live_scores(admin: User = Depends(require_admin)):
    """Manually trigger live scores refresh and broadcast (admin only)"""
    try:
        live_scores = await live_score_service.get_live_scores()
        
        # Broadcast to all connected WebSocket clients
        await manager.broadcast({
            "type": "live_scores_update",
            "data": live_scores,
            "timestamp": datetime.now().isoformat()
        })
        
        return {
            "success": True,
            "message": "Live scores refreshed and broadcasted",
            "games_count": len(live_scores),
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to refresh live scores: {str(e)}"
        )

@app.get("/api/prediction-locks")
async def get_prediction_locks():
    """Get current prediction lock status for all games"""
    try:
        locks = await live_score_service.check_prediction_locks()
        return {
            "success": True,
            "prediction_locks": locks,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to check prediction locks: {str(e)}"
        )

def _count_model_predictions() -> int:
    db = SessionLocal()
    try:
        return db.query(ModelPrediction).count()
    except Exception:
        return 0
    finally:
        db.close()


@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "NHL Daily Predictions",
        "model_predictions": _count_model_predictions(),
        "live_scores_active": live_score_updater is not None,
        "timestamp": datetime.now().isoformat()
    }

if __name__ == "__main__":
    print("🏒 NHL Daily Predictions")
    print("=" * 50)
    
    # Get port from environment variable (for Docker/cloud deployments)
    port = int(os.getenv("PORT", 8001))
    host = os.getenv("HOST", "0.0.0.0")  # 0.0.0.0 for Docker containers
    
    print(f"🌐 Starting server on {host}:{port}")
    print("=" * 50)
    
    # Trust X-Forwarded-For only from the reverse proxy (nginx on the same host by default), so the rate
    # limiter sees each real client and a client can't fake its address.
    uvicorn.run(app, host=host, port=port, proxy_headers=True,
                forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1,::1"))
