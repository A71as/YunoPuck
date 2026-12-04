"""
Pipeline steps, as plain functions the Airflow DAGs call (and tests call directly).

    land -> load -> dbt_build -> quality

Paths come from environment variables so the same code runs on Windows, in
WSL under Airflow, and later on a server:

    YUNOPUCK_LAKE_URL      lake root (default: <repo>/lake; s3://... later)
    YUNOPUCK_WAREHOUSE     DuckDB file (default: <repo>/warehouse/yunopuck.duckdb)
    YUNOPUCK_DBT           dbt executable (default: dbt)
    DISCORD_WEBHOOK_URL  where failures are posted (optional)
"""
import logging
import os
import subprocess
import tempfile
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Dict, Optional

import duckdb
import requests

from yunopuck.ingest import backfill_season
from yunopuck.ingest import land_snapshots as land_snapshots_into
from yunopuck.lake import Lake
from yunopuck.nhl import NHLClient
from yunopuck import quality as dq
from yunopuck.warehouse import Warehouse, tune

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.append(str(REPO))   # the app's modules (database, teams, early_picks) live at the repo root

from early_picks import AHEAD_DAYS  # noqa: E402  (days ahead that get an early pick; the site's calendar ends there)


class DataQualityFailed(Exception):
    """At least one data-quality check failed."""


def lake_url() -> str:
    return os.getenv("YUNOPUCK_LAKE_URL", str(REPO / "lake"))


def artifacts_dir() -> str:
    """Trained models: YUNOPUCK_ARTIFACTS (a data volume on the server, D24), else ml/artifacts in the repo."""
    return os.getenv("YUNOPUCK_ARTIFACTS", str(REPO / "ml" / "artifacts"))


def warehouse_path() -> str:
    return os.getenv("YUNOPUCK_WAREHOUSE", str(REPO / "warehouse" / "yunopuck.duckdb"))


def current_season(today: Optional[date] = None) -> str:
    """'20262027' from September 2026 through August 2027 (the offseason keeps the season that ended)."""
    today = today or date.today()
    start = today.year if today.month >= 9 else today.year - 1
    return f"{start}{start + 1}"


def land(season: Optional[str] = None, client: Optional[NHLClient] = None, lake: Optional[Lake] = None,
         today: Optional[date] = None) -> Dict[str, int]:
    """Land every finished game of the season not yet in the lake (resumable)."""
    season = season or current_season(today)
    return backfill_season(client or NHLClient(), lake or Lake(lake_url()), season)


class SnapshotsIncomplete(Exception):
    """Some roster or schedule snapshots failed to land (the rest did)."""


def land_snapshots(season: Optional[str] = None, client: Optional[NHLClient] = None, lake: Optional[Lake] = None,
                   today: Optional[date] = None) -> Dict[str, int]:
    """Land today's standings and every team's roster and schedule; fail the task if any snapshot failed."""
    today = today or date.today()
    season = season or current_season(today)
    stats = land_snapshots_into(client or NHLClient(), lake or Lake(lake_url()), season, today)
    if stats["failed"]:
        total = sum(stats.values())
        raise SnapshotsIncomplete(f"{stats['failed']} of {total} snapshots failed for {season} on {today}: {stats}")
    return stats


def land_team_stats(season: Optional[str] = None, client: Optional[NHLClient] = None, lake: Optional[Lake] = None,
                    today: Optional[date] = None) -> str:
    """Land the NHL's team season totals (record, goals, power play, penalty kill) for the Tonight page's team view.
    One polite request through NHLClient; MoneyPuck's team file lands with ``land_moneypuck_all``."""
    from yunopuck.ingest import land_team_summary
    return land_team_summary(client or NHLClient(), lake or Lake(lake_url()), season or current_season(today))


class MoneyPuckIncomplete(Exception):
    """A MoneyPuck file failed to download or validate."""


def land_moneypuck(client=None, lake: Optional[Lake] = None, today: Optional[date] = None) -> Dict[str, int]:
    """Re-land the current season's MoneyPuck shots and team files (updated nightly); fail the task on errors."""
    from yunopuck.moneypuck import MoneyPuckClient, land_moneypuck as land_files
    season = current_season(today)
    stats = land_files(client or MoneyPuckClient(), lake or Lake(lake_url()), [season], current=season)
    if stats["failed"]:
        raise MoneyPuckIncomplete(f"{stats['failed']} MoneyPuck file(s) failed for {season}: {stats}")
    return stats


def land_moneypuck_all(client=None, lake: Optional[Lake] = None, today: Optional[date] = None) -> Dict[str, int]:
    """The daily MoneyPuck step: shots and team files, then the skaters, goalies and lines files the Trade Block
    reads. Both sets run even if one fails; the task fails afterwards if any file failed."""
    from yunopuck.moneypuck import MoneyPuckClient, land_moneypuck as land_files, land_players
    client, lake, season = client or MoneyPuckClient(), lake or Lake(lake_url()), current_season(today)
    totals = {"landed": 0, "skipped": 0, "failed": 0}
    for land_set in (land_files, land_players):
        for k, v in land_set(client, lake, [season], current=season).items():
            totals[k] += v
    if totals["failed"]:
        raise MoneyPuckIncomplete(f"{totals['failed']} MoneyPuck file(s) failed for {season}: {totals}")
    return totals


def load(warehouse: Optional[str] = None, lake: Optional[Lake] = None) -> Dict[str, int]:
    wh = Warehouse(warehouse or warehouse_path(), lake or Lake(lake_url()))
    try:
        wh.setup()
        stats = wh.load_play_by_play()
        wh.load_trade_block_sources()   # roster snapshots + MoneyPuck player files, whatever the lake holds
        wh.load_team_sources()          # MoneyPuck team file + NHL team season totals (the Tonight page's team view)
        return stats
    finally:
        wh.close()


def dbt_build(run: Callable = subprocess.run, dbt: Optional[str] = None, project_dir: Optional[str] = None,
              warehouse: Optional[str] = None) -> None:
    """`dbt build` (models + tests) against the warehouse; raises if any model or test fails."""
    project_dir = project_dir or str(REPO / "dbt" / "yunopuck")
    env = dict(os.environ, YUNOPUCK_WAREHOUSE=warehouse or warehouse_path())
    # Run from an empty temp folder: dbt's CLI loads the first .env it finds walking up from the working directory,
    # and from the repo that is the server's root-only secrets file. dbt needs nothing from it (paths are absolute
    # or relative to the project), and on the server the airflow user can't read it.
    with tempfile.TemporaryDirectory(prefix="dbt-") as cwd:
        run([dbt or os.getenv("YUNOPUCK_DBT", "dbt"), "build", "--project-dir", project_dir,
             "--profiles-dir", project_dir], env=env, check=True, cwd=cwd)


def quality(warehouse: Optional[str] = None, webhook: Optional[str] = None, post: Callable = requests.post) -> list:
    """Run data-quality checks, record them, alert on failure, and fail the task if any check failed."""
    con = tune(duckdb.connect(warehouse or warehouse_path()))
    try:
        results = dq.run_checks(con)
        dq.write_results(con, os.getenv("AIRFLOW_CTX_DAG_RUN_ID", "manual"), results)
    finally:
        con.close()
    dq.alert(results, webhook if webhook is not None else os.getenv("DISCORD_WEBHOOK_URL"), post=post)
    failed = [r.name for r in results if r.status == "fail"]
    if failed:
        raise DataQualityFailed(", ".join(failed))
    return results


def _latest(artifacts: str, pattern: str) -> Optional[Path]:
    found = sorted(Path(artifacts).glob(pattern)) if Path(artifacts).exists() else []
    return found[-1] if found else None


def score(warehouse: Optional[str] = None, artifacts: Optional[str] = None) -> str:
    """Rescore every shot out-of-fold with the selected xG recipe (each season by a model trained only on
    the seasons before it), into marts.shot_xg and marts.team_game_xg. XGBoost runs on YUNOPUCK_XGB_DEVICE
    (default cpu; cuda where a GPU is available)."""
    import json
    from yunopuck.ml.score import recipe_from_metrics, score_out_of_fold
    model_path = _latest(artifacts or artifacts_dir(), "xg_test_*/model.pkl")
    if model_path is None:
        logger.warning("No trained xG model yet; skipping shot scoring")
        return "skipped: no xG model"
    metrics = json.loads((model_path.parent / "metrics.json").read_text())
    factory, window, version = recipe_from_metrics(metrics, device=os.getenv("YUNOPUCK_XGB_DEVICE", "cpu"))
    con = tune(duckdb.connect(warehouse or warehouse_path()))
    try:
        plan = score_out_of_fold(con, factory, window=window, model_version=version)
    finally:
        con.close()
    return f"scored out-of-fold: {len(plan)} seasons with {version}"


def _model_version(model_path) -> str:
    """Artifact folder plus training time: retraining reuses the folder, and the forward test must know which
    model made each pick (D23)."""
    import json
    from pathlib import Path
    trained = json.loads((Path(model_path).parent / "metrics.json").read_text()).get("trained_at")
    return f"{Path(model_path).parent.name}@{trained}" if trained else Path(model_path).parent.name


def _lineup_mode(model_path) -> Optional[str]:
    """"projected" for a lineup-aware model (D22), None for a model trained before it."""
    import json
    from pathlib import Path
    return json.loads((Path(model_path).parent / "metrics.json").read_text()).get("lineups")


def forecast(warehouse: Optional[str] = None, artifacts: Optional[str] = None,
             client: Optional[NHLClient] = None, today: Optional[date] = None) -> str:
    """Predict today's unplayed games with the latest win model and keep the first prediction (forward test)."""
    import joblib
    from yunopuck.ml.forward import record_predictions
    from yunopuck.ml.winprob import load_team_games
    model_path = _latest(artifacts or artifacts_dir(), "winprob_test_*/model.pkl")
    if model_path is None:
        logger.warning("No trained win-probability model yet; skipping forecast")
        return "skipped: no win-probability model"
    upcoming = (client or NHLClient()).upcoming_games(today or date.today())
    if upcoming.empty:
        return "no upcoming games today"
    mode = _lineup_mode(model_path)
    con = tune(duckdb.connect(warehouse or warehouse_path()))
    try:
        history, model = load_team_games(con, lineups=mode), joblib.load(model_path)
        preds = _predict_games(con, upcoming, history, model, mode)
        new = record_predictions(con, preds, model_version=_model_version(model_path))
    finally:
        con.close()
    return f"{new} new predictions for {len(upcoming)} upcoming games"


def _predict_games(con, upcoming, history, model, mode, inputs=None):
    """One game day's picks with the pick context: the shared core of forecast (the pick that counts) and
    forecast_ahead (early picks). ``upcoming`` must be a single day (a team plays once).
    ``inputs`` are the already loaded (shots, player_games) for a lineup-aware model."""
    from yunopuck.ml.forward import predict_upcoming
    tonight = None
    if mode:   # D21: the early-afternoon pick assumes each team's last starter and lineup repeat
        from yunopuck.ml.lineup import load_inputs, tonights_lineups
        tonight = tonights_lineups(*(inputs or load_inputs(con)), upcoming)
    preds = predict_upcoming(history, upcoming, model, lineups=tonight)
    preds["context"] = _pick_context(con, preds, history, model)
    return preds


def forecast_ahead(warehouse: Optional[str] = None, artifacts: Optional[str] = None,
                   client: Optional[NHLClient] = None, today: Optional[date] = None, days: int = AHEAD_DAYS) -> str:
    """Early picks: predict the unplayed games from today through ``days`` days ahead, one day per batch, with
    the latest win model and each team's projected lineup. Everything is as of today's data, so these picks are
    provisional: they replace the whole of marts.early_predictions on every run and are never graded. The pick
    that counts is still made on game day by ``forecast`` (marts.forward_predictions), which this never touches."""
    import joblib
    import pandas as pd
    from yunopuck.ml.forward import record_early_predictions
    from yunopuck.ml.winprob import load_team_games
    model_path = _latest(artifacts or artifacts_dir(), "winprob_test_*/model.pkl")
    if model_path is None:
        logger.warning("No trained win-probability model yet; skipping early picks")
        return "skipped: no win-probability model"
    client, today = client or NHLClient(), today or date.today()
    schedule, failures = [], []
    for offset in range(days + 1):      # one /score request per day
        day = today + timedelta(days=offset)
        try:
            games = client.upcoming_games(day)
        except Exception as exc:        # one bad day must not cost the others their early picks
            logger.warning("No schedule for %s, no early picks that day: %s", day, exc)
            failures.append(exc)
            continue
        if not games.empty:
            schedule.append(games)
    if failures and len(failures) == days + 1:
        raise failures[-1]              # the NHL feed is down: keep yesterday's early picks and alert
    mode = _lineup_mode(model_path)
    con = tune(duckdb.connect(warehouse or warehouse_path()))
    try:
        preds = []
        if schedule:
            history, model = load_team_games(con, lineups=mode), joblib.load(model_path)
            inputs = None
            if mode:
                from yunopuck.ml.lineup import load_inputs
                inputs = load_inputs(con)
            preds = [_predict_games(con, games, history, model, mode, inputs) for games in schedule]
        preds = pd.concat(preds, ignore_index=True) if preds else None
        n = record_early_predictions(con, preds, model_version=_model_version(model_path))
    finally:
        con.close()
    return f"{n} early picks for {sum(len(g) for g in schedule)} upcoming games over the next {days} days"


def _pick_context(con, preds, history, model) -> list:
    """The facts behind each pick (yunopuck.ml.context). The pick is never held up by them: if the goalie tables
    can't be read the context just leaves the goalie out."""
    from yunopuck.ml.context import build_contexts, load_goalie_inputs
    try:
        goalie_games, names = load_goalie_inputs(con)
    except duckdb.Error as exc:
        logger.warning("No goalie facts for the pick context: %s", exc)
        goalie_games, names = None, {}
    return build_contexts(preds, history, model, goalie_games, names)


def repick(warehouse: Optional[str] = None, artifacts: Optional[str] = None,
           client: Optional[NHLClient] = None, today: Optional[date] = None) -> str:
    """D21 game-time decisions: re-pick today's unstarted games against tonight's active rosters (NHL rosterSpots).
    Where a projected skater or the projected starter is off the roster and that moves the pick 2+ points (or flips
    it) against the same model's projected pick,
    the update goes to marts.pick_updates. The forward test keeps scoring the early-afternoon pick."""
    import joblib
    import pandas as pd
    from yunopuck.ml.forward import game_time_updates, predict_upcoming, record_pick_updates
    from yunopuck.ml.lineup import load_inputs, tonights_lineups
    from yunopuck.ml.winprob import load_team_games
    model_path = _latest(artifacts or artifacts_dir(), "winprob_test_*/model.pkl")
    mode = _lineup_mode(model_path) if model_path else None
    if not mode:
        return "skipped: the live model has no lineup features"
    client = client or NHLClient()
    upcoming = client.upcoming_games(today or date.today())
    if upcoming.empty:
        return "no unstarted games today"
    rosters = pd.concat([client.game_roster(int(g)) for g in upcoming["game_id"]], ignore_index=True)
    con = tune(duckdb.connect(warehouse or warehouse_path()))
    try:
        ids = ", ".join(str(int(g)) for g in upcoming["game_id"])
        first = con.execute(f"select game_id, home_win_prob from marts.forward_predictions where game_id in ({ids})").df()
        shots, player_games = load_inputs(con)
        history, model = load_team_games(con, lineups=mode), joblib.load(model_path)
        projected = predict_upcoming(history, upcoming, model, lineups=tonights_lineups(shots, player_games, upcoming))
        roster_aware = predict_upcoming(history, upcoming, model,
                                        lineups=tonights_lineups(shots, player_games, upcoming, available=rosters))
        ups = game_time_updates(first, projected, roster_aware).assign(
            reason="tonight's roster changed the projected lineup or starter")
        n = record_pick_updates(con, ups, model_version=_model_version(model_path))
    finally:
        con.close()
    return f"{n} game-time updates for {len(upcoming)} unstarted games"


def backtest(warehouse: Optional[str] = None, artifacts: Optional[str] = None,
             seasons=(20252026, 20262027)) -> str:
    """Replay ``seasons`` with the latest win model, up to the first day of the live forward test (or today),
    into marts.backtest_predictions. Seasons the model trained on are refused."""
    import json
    import joblib
    import pandas as pd
    from yunopuck.ml.backtest import backtest_predictions, record_backtest
    from yunopuck.ml.winprob import load_team_games
    model_path = _latest(artifacts or artifacts_dir(), "winprob_test_*/model.pkl")
    if model_path is None:
        logger.warning("No trained win-probability model yet; skipping backtest")
        return "skipped: no win-probability model"
    train_seasons = json.loads((model_path.parent / "metrics.json").read_text())["train_seasons"]
    mode = _lineup_mode(model_path)
    con = tune(duckdb.connect(warehouse or warehouse_path()))
    try:
        has_forward = con.execute("""select count(*) from information_schema.tables
                                     where table_schema = 'marts' and table_name = 'forward_predictions'""").fetchall()[0][0]
        start = con.execute("select min(game_date) from marts.forward_predictions").fetchall()[0][0] if has_forward else None
        before = pd.Timestamp(start) if start is not None else pd.Timestamp(date.today())
        preds = backtest_predictions(load_team_games(con, lineups=mode), joblib.load(model_path), train_seasons, seasons, before)
        new = record_backtest(con, preds, model_version=_model_version(model_path))
    finally:
        con.close()
    return f"{new} new backtested picks ({len(preds)} games in {list(seasons)} before {before.date()})"


def backup() -> str:
    """D24: copy what the lake can't rebuild (live picks, models, the app's picks) into the lake's backups/."""
    import sys
    from yunopuck import ops
    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))
    import database
    m = ops.backup(Lake(lake_url()), warehouse_path(), artifacts_dir(), database.SessionLocal)
    return (f"backup {m['stamp']}: {m['warehouse'].get('forward_predictions', 0)} live picks, "
            f"{len(m['artifacts'])} model files, {sum(m['app'].values())} app rows")


def model_summary_path() -> str:
    """YUNOPUCK_MODEL_SUMMARY, else next to the warehouse file (in Compose the repo is read-only)."""
    return os.getenv("YUNOPUCK_MODEL_SUMMARY") or str(Path(warehouse_path()).parent / "model_summary.json")


def export_model_summary(warehouse: Optional[str] = None, artifacts: Optional[str] = None,
                         session_factory=None) -> str:
    """Serve the numbers behind the site's 'Our Model' page (the app can't read DuckDB): one row in the app
    database's model_summary table (replaced on every run), plus the JSON file as a fallback."""
    import json
    import sys
    from yunopuck.site_summary import build_summary, write_summary
    con = duckdb.connect(warehouse or warehouse_path(), read_only=True)
    try:
        summary = build_summary(con, artifacts or artifacts_dir())
    finally:
        con.close()
    path = model_summary_path()
    write_summary(summary, path)

    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))   # the app's modules live at the repo root
    import database
    database.Base.metadata.create_all(bind=database.engine) if session_factory is None else None
    session = (session_factory or database.SessionLocal)()
    try:
        session.merge(database.ModelSummary(id=1, payload=json.dumps(summary), generated_at=summary["generated_at"]))
        session.commit()
    finally:
        session.close()
    return path


def _lines_with_players(lines, names_by_team: Dict[str, Dict[str, int]]):
    """Attach NHL ids to MoneyPuck's line names. The name field lists the players in one string; each known skater of
    the team whose name appears in it is a member, in the order they appear (separator-agnostic)."""
    out = []
    for team, line_type, rank, name, toi, gp in lines:
        known = names_by_team.get(team, {})
        found = sorted((name.find(n), n, pid) for n, pid in known.items() if n and n in name)
        if found:
            names, ids = [n for _, n, _ in found], [pid for _, _, pid in found]
        else:
            names, ids = [part.strip() for part in name.split(" - ")], [None] * len(name.split(" - "))
        out.append((team, line_type, rank, ids, names, toi, gp))
    return out


def export_trade_block(warehouse: Optional[str] = None, session_factory=None) -> Dict[str, Optional[int]]:
    """Copy what the Trade Block page needs from the warehouse into the app database (the app can't read DuckDB):
    one row per player (MoneyPuck stats + NHL headshot + hand-kept contract), the top lines and pairings per team,
    the cap ceilings and a one-row meta. Every table is replaced in one transaction, so a re-run is idempotent.
    Covers the latest season in the skaters mart; a warehouse without the marts exports nothing."""
    import json
    import sys
    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))
    import database

    con = duckdb.connect(warehouse or warehouse_path(), read_only=True)
    try:
        tables = {t for (t,) in con.execute(
            "select table_name from information_schema.tables where table_schema in ('marts', 'staging')").fetchall()}
        season = (con.execute("select max(season) from marts.mart_skater_season_stats").fetchone()[0]
                  if "mart_skater_season_stats" in tables else None)
        players, lines, caps, contracts = [], [], [], []
        if season is not None:
            players = con.execute("""
                with stats as (
                    select player_id, season, player_name, team, position, position_group, games_played, toi_minutes,
                           goals, assists, points, xg_diff_per60, game_score, game_score_per_game,
                           null::double as save_pct, null::double as gsax, null::double as gsax_per60
                    from marts.mart_skater_season_stats where season = ?
                    union all
                    select player_id, season, player_name, team, 'G', 'G', games_played, toi_minutes,
                           null, null, null, null, null, null, save_pct, gsax, gsax_per60
                    from marts.mart_goalie_season_stats where season = ?
                ),
                everyone as (
                    select coalesce(s.player_id, c.player_id) as player_id, s.season,
                           coalesce(s.player_name, c.player_name) as player_name,
                           coalesce(s.team, c.team_abbrev) as team, c.team_abbrev as contract_team,
                           coalesce(s.position, c.position) as position,
                           coalesce(s.position_group, case c.position when 'G' then 'G' when 'D' then 'D' else 'F' end)
                               as position_group,
                           s.games_played, s.toi_minutes, s.goals, s.assists, s.points, s.xg_diff_per60, s.game_score,
                           s.game_score_per_game, s.save_pct, s.gsax, s.gsax_per60,
                           c.cap_hit, c.contract_end_season, c.expiry_status
                    from stats s full outer join marts.contracts c on c.player_id = s.player_id
                )
                select e.player_id, e.season, e.player_name, e.team, e.contract_team, e.position, e.position_group,
                       h.headshot_url, cast(h.birth_date as varchar), e.games_played, e.toi_minutes, e.goals,
                       e.assists, e.points, e.xg_diff_per60, e.game_score, e.game_score_per_game, e.save_pct, e.gsax,
                       e.gsax_per60, e.cap_hit, e.contract_end_season, e.expiry_status
                from everyone e
                left join marts.mart_player_headshots h on h.player_id = e.player_id and h.season = ?
                """, [season, season, season]).fetchall()
            names_by_team: Dict[str, Dict[str, int]] = {}
            for team, name, pid in con.execute(
                    "select distinct team, player_name, player_id from staging.stg_mp_skaters where season = ?",
                    [season]).fetchall():
                names_by_team.setdefault(team, {})[name] = pid
            lines = _lines_with_players(con.execute("""
                select team, line_type, line_rank, line_name, toi_minutes, games_played
                from marts.mart_team_lines where season = ?""", [season]).fetchall(), names_by_team)
            caps = con.execute("select season, cap_ceiling from marts.cap_ceiling").fetchall()
            contracts = con.execute("select player_id from marts.contracts").fetchall()
    finally:
        con.close()

    database.Base.metadata.create_all(bind=database.engine) if session_factory is None else None
    session = (session_factory or database.SessionLocal)()
    try:
        for model in (database.TradeBlockPlayer, database.TradeBlockLine, database.TradeBlockCap):
            session.query(model).delete()
        session.add_all(database.TradeBlockPlayer(**dict(zip(
            ("player_id", "season", "player_name", "team", "contract_team", "position", "position_group",
             "headshot_url", "birth_date", "games_played", "toi_minutes", "goals", "assists", "points",
             "xg_diff_per60", "game_score", "game_score_per_game", "save_pct", "gsax", "gsax_per60", "cap_hit",
             "contract_end_season", "expiry_status"), row))) for row in players)
        session.add_all(database.TradeBlockLine(team=t, line_type=lt, line_rank=r, player_ids=json.dumps(ids),
                                                player_names=json.dumps(names), toi_minutes=toi, games_played=gp)
                        for t, lt, r, ids, names, toi, gp in lines)
        session.add_all(database.TradeBlockCap(season=s, cap_ceiling=c) for s, c in caps)
        session.merge(database.TradeBlockMeta(id=1, season=season, contracts_loaded=len(contracts)))
        session.commit()
    finally:
        session.close()
    return {"season": season, "players": len(players), "lines": len(lines), "caps": len(caps),
            "contracts": len(contracts)}


TEAM_STATS_COLUMNS = ("team", "season", "games_played", "wins", "losses", "ot_losses", "points", "goals_for",
                      "goals_against", "goals_for_per_game", "goals_against_per_game", "xgf_pct_5v5", "cf_pct_5v5",
                      "power_play_pct", "penalty_kill_pct")


def export_team_stats(warehouse: Optional[str] = None, session_factory=None) -> Dict[str, Optional[int]]:
    """Copy the latest season of ``marts.mart_team_season_stats`` into the app database (team_season_stats), which the
    Tonight page's team view reads. The table is replaced in one transaction, so a re-run is idempotent; a warehouse
    without the mart exports nothing (and leaves the table alone)."""
    import sys
    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))
    import database

    con = duckdb.connect(warehouse or warehouse_path(), read_only=True)
    try:
        have = con.execute("select count(*) from information_schema.tables where table_schema = 'marts' "
                           "and table_name = 'mart_team_season_stats'").fetchone()[0]
        season = rows = None
        if have:
            season = con.execute("select max(season) from marts.mart_team_season_stats").fetchone()[0]
            if season is not None:
                rows = con.execute(f"select {', '.join(TEAM_STATS_COLUMNS)} from marts.mart_team_season_stats "
                                   "where season = ? and team is not null", [season]).fetchall()
    finally:
        con.close()
    if rows is None:
        return {"season": None, "teams": 0}

    database.Base.metadata.create_all(bind=database.engine) if session_factory is None else None
    session = (session_factory or database.SessionLocal)()
    try:
        session.query(database.TeamSeasonStats).delete()
        session.add_all(database.TeamSeasonStats(**dict(zip(TEAM_STATS_COLUMNS, row))) for row in rows)
        session.commit()
    finally:
        session.close()
    return {"season": season, "teams": len(rows)}


def export_predictions(warehouse: Optional[str] = None, session_factory=None) -> int:
    """Copy forward predictions from the warehouse into the app database (model_predictions), using the
    app's canonical team names. Only games not exported yet are added. Returns how many were new.

    Early picks (marts.early_predictions, made days ahead) are served too, as provisional rows, for games with no
    official pick yet: they are overwritten each run, replaced by the official pick once it exists, removed when
    the game drops off the schedule, and never reach the graded predictions table (sync_app_picks)."""
    import database
    from teams import canonical_name

    con = duckdb.connect(warehouse or warehouse_path(), read_only=True)
    try:
        has_context = con.execute("""select count(*) from information_schema.columns where table_schema = 'marts'
                                     and table_name = 'forward_predictions' and column_name = 'context'""").fetchall()[0][0]
        rows = con.execute(f"""select game_id, cast(cast(game_date as date) as varchar), home_team, away_team, home_win_prob,
                                     model_version, features, {'context' if has_context else 'null'}
                              from marts.forward_predictions""").fetchall()
        tables = {t for (t,) in con.execute(
            "select table_name from information_schema.tables where table_schema = 'marts'").fetchall()}
        backtested = con.execute("""select game_id, cast(cast(game_date as date) as varchar), home_team, away_team, home_win_prob
                                    from marts.backtest_predictions""").fetchall() if "backtest_predictions" in tables else []
        updates = con.execute("""select game_id, home_win_prob, features, model_version
                                 from marts.pick_updates""").fetchall() if "pick_updates" in tables else []
        early = con.execute("""select game_id, cast(cast(game_date as date) as varchar), home_team, away_team, home_win_prob,
                                      model_version, features, context
                               from marts.early_predictions""").fetchall() if "early_predictions" in tables else []
        results = {gid: (winner, hs, aws) for gid, winner, hs, aws in con.execute(
            "select game_id, winner, home_score, away_score from marts.fct_games").fetchall()} if "fct_games" in tables else {}
    finally:
        con.close()
    database.Base.metadata.create_all(bind=database.engine) if session_factory is None else None
    session = (session_factory or database.SessionLocal)()
    try:
        served = {r.game_id: r for r in session.query(database.ModelPrediction).all()}
        new = []
        for gid, day, home, away, p, version, features, context in rows:
            home, away = canonical_name(home), canonical_name(away)
            row = served.get(gid)
            if row is None:
                new.append(database.ModelPrediction(game_id=gid, game_date=day, home_team=home, away_team=away,
                                                    home_win_prob=p, model_version=version, features=features,
                                                    context=context, provisional=False))
            elif row.provisional:    # the official pick replaces the early one
                row.game_date, row.home_team, row.away_team = day, home, away
                row.home_win_prob, row.model_version, row.features, row.context = p, version, features, context
                row.provisional = False
                row.predicted_at = database.utcnow()
        session.add_all(new)
        session.commit()
        for gid, p, features, version in updates:   # D21 game-time update: served on the site, never graded
            row = served.get(gid)
            if row is not None and not row.provisional:
                row.home_win_prob, row.features, row.model_version = p, features, f"{version} (game-time update)"
        session.commit()
        official = {gid for gid, *_ in rows}
        wanted = set()
        for gid, day, home, away, p, version, features, context in early:   # provisional: overwritten every run
            if gid in official:
                continue
            wanted.add(gid)
            home, away = canonical_name(home), canonical_name(away)
            row = served.get(gid)
            if row is None:
                session.add(database.ModelPrediction(game_id=gid, game_date=day, home_team=home, away_team=away,
                                                     home_win_prob=p, model_version=version, features=features,
                                                     context=context, provisional=True))
            elif row.provisional:
                row.game_date, row.home_team, row.away_team = day, home, away
                row.home_win_prob, row.model_version, row.features, row.context = p, version, features, context
                row.predicted_at = database.utcnow()
        for gid, row in served.items():   # a postponed or removed game leaves no stale early pick behind
            if row.provisional and gid not in wanted and gid not in official:
                session.delete(row)
        session.commit()
        picks = [(gid, day, home, away, p, "") for gid, day, home, away, p, *_ in rows]
        picks += [(gid, day, home, away, p, BACKTEST_NOTE) for gid, day, home, away, p in backtested]
        sync_app_picks(session, picks, results)
        return len(new)
    finally:
        session.close()


BACKTEST_NOTE = "Backtested: picked after the game from data available before puck drop."


def sync_app_picks(session, picks, results: Dict) -> Dict[str, int]:
    """Put model picks in the app's predictions table, which the accuracy tiles and analytics pages read.

    picks: (game_id, YYYY-MM-DD, home, away, home_win_prob, note); results: game_id -> (winner, home, away score).
    A pick already in the table (made earlier, on the site or by a previous run) is never changed; only its
    result is filled in once the game is final. Backtested picks carry BACKTEST_NOTE so the site can say so."""
    import database
    from teams import canonical_name
    Prediction = database.Prediction
    created = graded = 0
    for gid, day, home, away, p, note in picks:
        home, away = canonical_name(home), canonical_name(away)
        row = (session.query(Prediction).filter(Prediction.game_id == str(gid)).first()
               or session.query(Prediction).filter(Prediction.game_id.is_(None),      # made on the site
                                                   Prediction.home_team == home, Prediction.away_team == away,
                                                   Prediction.game_date == day).first())
        if row is None:
            home_prob = int(round(p * 100))
            row = Prediction(home_team=home, away_team=away, game_date=day, game_id=str(gid), user_id=None,
                             home_prob=home_prob, away_prob=100 - home_prob,
                             confidence=max(1, min(10, 1 + round(abs(p - 0.5) * 18))),   # same scale as /api/analyze
                             predicted_winner="home" if home_prob > 50 else "away", analysis_text=note,
                             is_locked=bool(note))
            session.add(row)
            created += 1
        if row.is_correct is None and gid in results:
            winner, home_score, away_score = results[gid]
            row.actual_winner, row.actual_home_score, row.actual_away_score = winner, home_score, away_score
            row.is_correct = row.predicted_winner == winner
            row.is_locked, row.game_status = True, "FINAL"
            graded += 1
    session.commit()
    if created or graded:
        database.update_accuracy_stats(session)
    logger.info("app picks: %d added, %d graded", created, graded)
    return {"created": created, "graded": graded}


def notify_failure(context: dict, webhook: Optional[str] = None, post: Callable = requests.post) -> bool:
    """Airflow on_failure_callback: post which DAG/task failed, and why, to Discord."""
    webhook = webhook if webhook is not None else os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook:
        logger.warning("Task failed but DISCORD_WEBHOOK_URL is not set; no alert sent")
        return False
    ti = context.get("task_instance")
    lines = [
        f"**YunoPuck pipeline failure**: `{context['dag'].dag_id}` / `{getattr(ti, 'task_id', '?')}`",
        f"run: {context.get('logical_date', '?')}, try {getattr(ti, 'try_number', '?')}",
        f"error: {context.get('exception', 'unknown')}",
    ]
    if getattr(ti, "log_url", None):
        lines.append(f"log: {ti.log_url}")
    post(webhook, json={"content": "\n".join(lines)[:1900]}, timeout=10)
    return True
