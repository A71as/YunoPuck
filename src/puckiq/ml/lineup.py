"""
Lineup-aware features for the win model (decision D21): who starts in goal and who dresses, valued only from
earlier games.

- Starting goalie: the goalie in net on the first shot each team faces. Quality = goals saved above expected
  per shot over his previous ``window`` games, shrunk toward league average (0) by ``shrink`` shots.
- Lineup strength: each skater's shot threat (individual xG per game over his previous ``window`` games,
  shrunk toward ``prior``), summed over tonight's dressed skaters and compared with the team's own lineups in
  its previous ``team_window`` games. Missing stars (injuries, scratches, trades) make the delta negative.

For training, the lineup is the one that actually dressed (known about an hour before puck drop). For the
nightly pick it is the projected lineup until the NHL posts the real one (see the runbook).
"""
import duckdb
import pandas as pd

GOALIE_WINDOW, GOALIE_SHRINK = 80, 300        # games; shots of league-average play mixed in (tuned on validation, 2026-12-03)
SKATER_WINDOW, SKATER_SHRINK, SKATER_PRIOR = 40, 10, 0.08   # games; games at the prior; replacement-level ixG/game
TEAM_WINDOW = 10
SHOTS_PER_GAME = 30                           # turns GSAx per shot into goals per game


def load_inputs(con: duckdb.DuckDBPyConnection, game_types=(2,)):
    """(shots, player_games) from the marts: every unblocked shot with its xG, and every dressed skater."""
    types = ", ".join(map(str, game_types))
    shots = con.execute(f"""
        select s.game_id, s.sort_order, g.team as defending_team, s.goalie_id, s.shooter_id, x.xg,
               cast(s.is_goal as integer) as is_goal, s.game_date
        from marts.fct_shot_attempts s
        join marts.shot_xg x using (game_id, event_id)
        join marts.fct_team_games g on g.game_id = s.game_id and g.is_home <> s.is_home
        where s.game_type in ({types}) and not s.is_empty_net and coalesce(s.goalie_id, 0) <> 0
        order by s.game_id, s.sort_order
    """).df()
    player_games = con.execute(f"""
        select game_id, team, player_id, game_date
        from staging.int_player_games
        where game_type in ({types}) and position_code <> 'G'
        order by game_id, player_id
    """).df()
    return shots, player_games


def starting_goalies(shots: pd.DataFrame) -> pd.DataFrame:
    """(game_id, team, goalie_id): the goalie in net on the first shot each team faced."""
    first = shots.sort_values(["game_id", "sort_order"]).groupby(["game_id", "defending_team"], sort=False).head(1)
    return first.rename(columns={"defending_team": "team"})[["game_id", "team", "goalie_id"]].reset_index(drop=True)


def goalie_quality(goalie_games: pd.DataFrame, window: int = GOALIE_WINDOW, shrink: int = GOALIE_SHRINK) -> pd.DataFrame:
    """Per (goalie, game): saves above expected per shot over his previous ``window`` games (shrunk)."""
    g = goalie_games.sort_values(["goalie_id", "game_date", "game_id"]).copy()
    g["gsax"] = g["xg_against"] - g["goals_against"]
    by = g.groupby("goalie_id", sort=False)
    prior = lambda col: by[col].transform(lambda s: s.shift(1).rolling(window, min_periods=1).sum()).fillna(0)
    g["gsax_per_shot"] = prior("gsax") / (prior("shots") + shrink).where(lambda d: d > 0, 1)
    return g[["goalie_id", "game_id", "gsax_per_shot"]].reset_index(drop=True)


def lineup_strength(player_games: pd.DataFrame, ixg: pd.DataFrame, window: int = SKATER_WINDOW,
                    shrink: int = SKATER_SHRINK, prior: float = SKATER_PRIOR, team_window: int = TEAM_WINDOW) -> pd.DataFrame:
    """Per (game, team): summed pre-game value of the dressed skaters, and its change vs the team's recent lineups."""
    pg = player_games.merge(ixg, on=["game_id", "player_id"], how="left").fillna({"ixg": 0.0})
    pg = pg.sort_values(["player_id", "game_date", "game_id"])
    by = pg.groupby("player_id", sort=False)
    total = by["ixg"].transform(lambda s: s.shift(1).rolling(window, min_periods=1).sum()).fillna(0)
    n = by.cumcount().clip(upper=window)
    pg["value"] = (total + shrink * prior) / (n + shrink).where(lambda d: d > 0, 1)
    team = pg.groupby(["game_id", "team"], as_index=False).agg(lineup_value=("value", "sum"),
                                                               game_date=("game_date", "first"))
    team = team.sort_values(["team", "game_date", "game_id"])
    usual = team.groupby("team", sort=False)["lineup_value"].transform(
        lambda s: s.shift(1).rolling(team_window, min_periods=1).mean())
    team["lineup_delta"] = (team["lineup_value"] - usual).fillna(0)
    return team[["game_id", "team", "lineup_value", "lineup_delta"]].reset_index(drop=True)


def team_lineup_features(shots: pd.DataFrame, player_games: pd.DataFrame) -> pd.DataFrame:
    """Per (game, team): starter's GSAx (goals per game) and the lineup delta."""
    starters = starting_goalies(shots)
    gg = (shots.groupby(["game_id", "goalie_id"], as_index=False)
          .agg(shots=("xg", "size"), xg_against=("xg", "sum"), goals_against=("is_goal", "sum"),
               game_date=("game_date", "first")))
    gg["game_date"] = pd.to_datetime(gg["game_date"])
    q = goalie_quality(gg)
    starters = starters.merge(q, on=["game_id", "goalie_id"], how="left")
    starters["goalie_gsax"] = starters["gsax_per_shot"].fillna(0) * SHOTS_PER_GAME
    ixg = shots.groupby(["game_id", "shooter_id"], as_index=False)["xg"].sum().rename(
        columns={"shooter_id": "player_id", "xg": "ixg"})
    pg = player_games.assign(game_date=pd.to_datetime(player_games["game_date"]))
    lines = lineup_strength(pg, ixg)
    return lines.merge(starters[["game_id", "team", "goalie_gsax"]], on=["game_id", "team"], how="left") \
                .fillna({"goalie_gsax": 0.0})
