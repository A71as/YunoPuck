"""
Database configuration and models for YunoPuck
PostgreSQL + SQLAlchemy ORM
"""
from sqlalchemy import create_engine, Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text, false as sa_false
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from datetime import datetime, timezone
import logging
import os
from local_env import load_local_env

load_local_env()

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (how the DateTime columns store it)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

# Database URL - supports both PostgreSQL and SQLite for development
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./skateiq.db"  # Fallback to SQLite for local development
)

# Handle Render.com PostgreSQL URL format (postgres:// -> postgresql://)
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# Create engine
engine = create_engine(
    DATABASE_URL,
    echo=False,  # Set to True for SQL query logging
    pool_pre_ping=True,  # Verify connections before using
)

# Session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for models
Base = declarative_base()


# ============================================================================
# DATABASE MODELS
# ============================================================================

class User(Base):
    """User account model"""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    username = Column(String(50), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True)
    is_premium = Column(Boolean, default=False)
    is_admin = Column(Boolean, default=False, nullable=False)  # may write results/locks, run admin jobs
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    predictions = relationship("Prediction", back_populates="user")
    
    def __repr__(self):
        return f"<User(username='{self.username}', email='{self.email}')>"


class Prediction(Base):
    """NHL game prediction model"""
    __tablename__ = "predictions"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # NULL for anonymous predictions
    
    # Game details
    home_team = Column(String(100), nullable=False, index=True)
    away_team = Column(String(100), nullable=False, index=True)
    game_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    game_id = Column(String(50), nullable=True, index=True)
    
    # Prediction data
    home_prob = Column(Integer, nullable=False)  # 0-100
    away_prob = Column(Integer, nullable=False)  # 0-100
    confidence = Column(Integer, nullable=False)  # 1-10
    predicted_winner = Column(String(10), nullable=False)  # "home" or "away"
    
    # Analysis text
    analysis_text = Column(Text, nullable=True)
    
    # Live scores and game status
    is_locked = Column(Boolean, default=False, nullable=False)  # Prediction locked when game starts
    game_status = Column(String(20), nullable=True)  # FUT, PRE, LIVE, CRIT, OFF, FINAL
    live_home_score = Column(Integer, nullable=True)
    live_away_score = Column(Integer, nullable=True)
    
    # Actual result (filled after game)
    actual_winner = Column(String(10), nullable=True)  # "home" or "away"
    actual_home_score = Column(Integer, nullable=True)
    actual_away_score = Column(Integer, nullable=True)
    is_correct = Column(Boolean, nullable=True)
    
    # Metadata
    created_at = Column(DateTime, default=utcnow, index=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    user = relationship("User", back_populates="predictions")
    
    def __repr__(self):
        return f"<Prediction({self.away_team} @ {self.home_team} on {self.game_date})>"


class ModelPrediction(Base):
    """Pre-game win probability from the trained YunoPuck model, exported by the pipeline
    (marts.forward_predictions). The web app serves these instead of LLM-generated numbers."""
    __tablename__ = "model_predictions"

    game_id = Column(Integer, primary_key=True)                 # NHL game id
    game_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    home_team = Column(String(100), nullable=False, index=True)  # canonical names (teams.py)
    away_team = Column(String(100), nullable=False, index=True)
    home_win_prob = Column(Float, nullable=False)              # 0..1
    model_version = Column(String(100), nullable=False)
    features = Column(Text, nullable=True)                     # JSON: the model inputs behind the probability
    context = Column(Text, nullable=True)                      # JSON: per-game facts for "Why this pick" (older rows: NULL)
    provisional = Column(Boolean, nullable=False, default=False, server_default=sa_false())  # early pick: made days ahead, never graded
    predicted_at = Column(DateTime, default=utcnow)


class ModelSummary(Base):
    """The numbers behind the "Our Model" page, exported by the pipeline (export_model_summary) as one JSON
    document. Always a single row (id 1); each export replaces it."""
    __tablename__ = "model_summary"

    id = Column(Integer, primary_key=True)
    payload = Column(Text, nullable=False)              # JSON from yunopuck.site_summary.build_summary
    generated_at = Column(String(40), nullable=False)   # ISO timestamp from the payload
    exported_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class TradeBlockPlayer(Base):
    """One row per player for the Trade Block page, exported by the pipeline (export_trade_block): MoneyPuck season
    stats and impact metrics, the NHL headshot, and the hand-kept contract (data/contracts.csv) when there is one."""
    __tablename__ = "trade_block_players"

    player_id = Column(Integer, primary_key=True)               # NHL player id
    season = Column(Integer, nullable=True)                     # 20262027
    player_name = Column(String(100), nullable=False)
    team = Column(String(3), nullable=False, index=True)        # where he played most (contract team if no stats)
    contract_team = Column(String(3), nullable=True)
    position = Column(String(2), nullable=True)                 # C L R D G
    position_group = Column(String(1), nullable=False)          # F, D or G
    headshot_url = Column(String(300), nullable=True)           # assets.nhle.com
    birth_date = Column(String(10), nullable=True)              # YYYY-MM-DD
    games_played = Column(Integer, nullable=True)
    toi_minutes = Column(Float, nullable=True)
    goals = Column(Float, nullable=True)
    assists = Column(Float, nullable=True)
    points = Column(Float, nullable=True)
    xg_diff_per60 = Column(Float, nullable=True)                # on-ice xGF - xGA per 60 (skaters)
    game_score = Column(Float, nullable=True)                   # MoneyPuck Game Score, season total
    game_score_per_game = Column(Float, nullable=True)
    save_pct = Column(Float, nullable=True)                     # goalies
    gsax = Column(Float, nullable=True)                         # goalies: xGoals - goals
    gsax_per60 = Column(Float, nullable=True)
    cap_hit = Column(Float, nullable=True)                      # dollars; null = no contract on file
    contract_end_season = Column(Integer, nullable=True)
    expiry_status = Column(String(3), nullable=True)            # UFA / RFA


class TradeBlockLine(Base):
    """A team's forward line or defense pairing by five-on-five ice time (line_rank 1 = most used)."""
    __tablename__ = "trade_block_lines"

    team = Column(String(3), primary_key=True)
    line_type = Column(String(10), primary_key=True)            # line | pairing
    line_rank = Column(Integer, primary_key=True)
    player_ids = Column(Text, nullable=False)                   # JSON list of NHL ids (null where a name didn't match)
    player_names = Column(Text, nullable=False)                 # JSON list of names, in line order
    toi_minutes = Column(Float, nullable=True)
    games_played = Column(Integer, nullable=True)


class TradeBlockCap(Base):
    """League cap ceiling per season (data/cap_ceiling.csv, hand-kept)."""
    __tablename__ = "trade_block_caps"

    season = Column(Integer, primary_key=True)
    cap_ceiling = Column(Float, nullable=False)


class TradeBlockMeta(Base):
    """Always one row (id 1): which season the export covers and how many contracts were on file."""
    __tablename__ = "trade_block_meta"

    id = Column(Integer, primary_key=True)
    season = Column(Integer, nullable=True)
    contracts_loaded = Column(Integer, nullable=False, default=0)
    exported_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class TeamSeasonStats(Base):
    """One row per team for the latest season (yunopuck.pipeline.export_team_stats): the Tonight page's team view.
    Record, goals, power play and penalty kill from the NHL; xGF% and CF% (five-on-five) from MoneyPuck.
    Percentages are fractions (0-1); a column is null where its source had no row for the team."""
    __tablename__ = "team_season_stats"

    team = Column(String(3), primary_key=True)
    season = Column(Integer, nullable=True)
    games_played = Column(Integer, nullable=True)
    wins = Column(Integer, nullable=True)
    losses = Column(Integer, nullable=True)
    ot_losses = Column(Integer, nullable=True)
    points = Column(Integer, nullable=True)
    goals_for = Column(Integer, nullable=True)
    goals_against = Column(Integer, nullable=True)
    goals_for_per_game = Column(Float, nullable=True)
    goals_against_per_game = Column(Float, nullable=True)
    xgf_pct_5v5 = Column(Float, nullable=True)
    cf_pct_5v5 = Column(Float, nullable=True)
    power_play_pct = Column(Float, nullable=True)
    penalty_kill_pct = Column(Float, nullable=True)
    exported_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class AccuracyStats(Base):
    """Aggregated accuracy statistics (for quick lookups)"""
    __tablename__ = "accuracy_stats"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # NULL for overall stats
    
    # Stats
    total_predictions = Column(Integer, default=0)
    correct_predictions = Column(Integer, default=0)
    accuracy_percentage = Column(Float, default=0.0)
    
    # Time-based stats
    last_7_days_total = Column(Integer, default=0)
    last_7_days_correct = Column(Integer, default=0)
    last_30_days_total = Column(Integer, default=0)
    last_30_days_correct = Column(Integer, default=0)
    
    # Confidence-based accuracy
    high_confidence_total = Column(Integer, default=0)  # Confidence 8-10
    high_confidence_correct = Column(Integer, default=0)
    medium_confidence_total = Column(Integer, default=0)  # Confidence 5-7
    medium_confidence_correct = Column(Integer, default=0)
    low_confidence_total = Column(Integer, default=0)  # Confidence 1-4
    low_confidence_correct = Column(Integer, default=0)
    
    # Team-specific stats (JSON string)
    best_teams = Column(Text, nullable=True)  # Teams with highest prediction accuracy
    worst_teams = Column(Text, nullable=True)  # Teams with lowest prediction accuracy
    
    # Metadata
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    def __repr__(self):
        return f"<AccuracyStats(user_id={self.user_id}, accuracy={self.accuracy_percentage}%)>"


# ============================================================================
# DATABASE INITIALIZATION
# ============================================================================

def _default_sql(column) -> str | None:
    """SQL literal for a column's scalar Python default (None if it has none, or it's a function)."""
    default = column.default
    if default is None or not getattr(default, "is_scalar", False):
        return None
    value = default.arg
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def upgrade_schema(bind=None, metadata=None) -> list:
    """Create missing tables, then add columns the models define but an existing table lacks
    (create_all never alters a table). New columns get the model's default, so existing rows stay valid.
    Returns the "table.column" names added. Safe to run on every start."""
    from sqlalchemy import inspect as sa_inspect, text
    bind = bind or engine
    metadata = metadata or Base.metadata
    metadata.create_all(bind=bind)
    inspector = sa_inspect(bind)
    planned = []
    for table in metadata.sorted_tables:
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            default = _default_sql(column)
            if not column.nullable and default is None:
                raise RuntimeError(f"Can't add required column {table.name}.{column.name} without a default; "
                                   "migrate it by hand")
            ddl = f"ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(dialect=bind.dialect)}"
            if default is not None:
                ddl += f" DEFAULT {default}" + ("" if column.nullable else " NOT NULL")
            planned.append((f"{table.name}.{column.name}", ddl))
    with bind.begin() as con:
        for _, ddl in planned:
            con.execute(text(ddl))
    added = [name for name, _ in planned]
    if added:
        logger.info("Database schema upgraded", extra={"added_columns": added})
    return added


def init_db():
    """Create missing tables and add missing columns (see upgrade_schema)."""
    upgrade_schema()
    logger.info("✅ Database tables ready")


def get_db():
    """Dependency for getting database sessions"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def get_or_create_overall_stats(db):
    """Get or create overall accuracy stats (user_id = NULL)"""
    stats = db.query(AccuracyStats).filter(AccuracyStats.user_id.is_(None)).first()
    if not stats:
        stats = AccuracyStats(user_id=None)
        db.add(stats)
        db.commit()
        db.refresh(stats)
    return stats


def update_accuracy_stats(db, user_id=None):
    """Recalculate and update accuracy statistics"""
    from datetime import timedelta
    
    # Get all predictions for this user (or all if user_id is None)
    query = db.query(Prediction).filter(Prediction.is_correct.isnot(None))
    if user_id:
        query = query.filter(Prediction.user_id == user_id)
    else:
        query = query.filter(Prediction.user_id.is_(None))
    
    # Overall stats
    total = query.count()
    correct = query.filter(Prediction.is_correct.is_(True)).count()
    accuracy = round((correct / total * 100) if total > 0 else 0, 1)
    
    # Last 7 days
    # By the game's date, not created_at: backtested picks are all written on the day of the backfill.
    seven_days_ago = (utcnow() - timedelta(days=7)).date().isoformat()
    last_7_query = query.filter(Prediction.game_date >= seven_days_ago)
    last_7_total = last_7_query.count()
    last_7_correct = last_7_query.filter(Prediction.is_correct.is_(True)).count()
    
    # Last 30 days
    thirty_days_ago = (utcnow() - timedelta(days=30)).date().isoformat()
    last_30_query = query.filter(Prediction.game_date >= thirty_days_ago)
    last_30_total = last_30_query.count()
    last_30_correct = last_30_query.filter(Prediction.is_correct.is_(True)).count()
    
    # Confidence-based accuracy
    high_conf_total = 0
    high_conf_correct = 0
    med_conf_total = 0
    med_conf_correct = 0
    low_conf_total = 0
    low_conf_correct = 0
    
    for pred in query.all():
        try:
            conf = int(pred.confidence) if pred.confidence else 5
            if conf >= 8:
                high_conf_total += 1
                if pred.is_correct:
                    high_conf_correct += 1
            elif conf >= 5:
                med_conf_total += 1
                if pred.is_correct:
                    med_conf_correct += 1
            else:
                low_conf_total += 1
                if pred.is_correct:
                    low_conf_correct += 1
        except (ValueError, TypeError):
            med_conf_total += 1
            if pred.is_correct:
                med_conf_correct += 1
    
    # Team-specific accuracy
    import json
    team_stats = {}
    for pred in query.all():
        for team in [pred.home_team, pred.away_team]:
            if team not in team_stats:
                team_stats[team] = {"total": 0, "correct": 0}
            team_stats[team]["total"] += 1
            if pred.is_correct:
                team_stats[team]["correct"] += 1
    
    # Calculate accuracy per team and sort
    team_accuracy = [
        {
            "team": team,
            "accuracy": round((ts["correct"] / ts["total"] * 100) if ts["total"] > 0 else 0, 1),
            "total": ts["total"],
            "correct": ts["correct"]
        }
        for team, ts in team_stats.items()
        if ts["total"] >= 3  # Only teams with 3+ predictions
    ]
    team_accuracy.sort(key=lambda x: x["accuracy"], reverse=True)
    
    best_teams = json.dumps(team_accuracy[:5]) if team_accuracy else None
    worst_teams = json.dumps(team_accuracy[-5:]) if team_accuracy else None
    
    # Update or create stats
    stats = db.query(AccuracyStats).filter(AccuracyStats.user_id == user_id).first()
    if not stats:
        stats = AccuracyStats(user_id=user_id)
        db.add(stats)
    
    stats.total_predictions = total
    stats.correct_predictions = correct
    stats.accuracy_percentage = accuracy
    stats.last_7_days_total = last_7_total
    stats.last_7_days_correct = last_7_correct
    stats.last_30_days_total = last_30_total
    stats.last_30_days_correct = last_30_correct
    stats.high_confidence_total = high_conf_total
    stats.high_confidence_correct = high_conf_correct
    stats.medium_confidence_total = med_conf_total
    stats.medium_confidence_correct = med_conf_correct
    stats.low_confidence_total = low_conf_total
    stats.low_confidence_correct = low_conf_correct
    stats.best_teams = best_teams
    stats.worst_teams = worst_teams
    stats.updated_at = utcnow()
    
    db.commit()
    db.refresh(stats)
    return stats


if __name__ == "__main__":
    print("🗄️  Initializing YunoPuck Database...")
    init_db()
    print("✅ Done!")
