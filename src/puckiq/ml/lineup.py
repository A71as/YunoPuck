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
from typing import Optional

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

    def prior(col):
        return by[col].transform(lambda s: s.shift(1).rolling(window, min_periods=1).sum()).fillna(0)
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


def _record_through(df: pd.DataFrame, key: str, cols, window: int) -> pd.DataFrame:
    """Rolling sums per ``key`` through each game, that game included (his record *after* it)."""
    df = df.sort_values([key, "game_date", "game_id"]).copy()
    by = df.groupby(key, sort=False)
    for c in cols:
        df[c + "_sum"] = by[c].transform(lambda s: s.rolling(window, min_periods=1).sum())
    df["n_through"] = (by.cumcount() + 1).clip(upper=window)
    return df


def _asof_before(left: pd.DataFrame, right: pd.DataFrame, by: str) -> pd.DataFrame:
    """For each left row, the latest right row with the same ``by`` dated strictly before it."""
    left, right = (d.assign(game_date=d["game_date"].astype("datetime64[ns]")) for d in (left, right))  # one precision
    return pd.merge_asof(left.sort_values("game_date"), right.sort_values("game_date"), on="game_date", by=by,
                         allow_exact_matches=False)


def projected_lineup_features(shots: pd.DataFrame, player_games: pd.DataFrame, schedule: pd.DataFrame,
                              available: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Per (game, team) in ``schedule``, the early-afternoon version of the lineup features (decision D21).

    Before the NHL posts tonight's lineup the pick assumes the team's previous game repeats: the same starting
    goalie and the same dressed skaters, each valued on his record through his last game. Tonight's actual
    lineup is never read, so this works for unplayed games and trains on exactly what the pick will know.

    ``available`` (team, player_id) is tonight's active roster, for game-time decisions: for the teams it lists,
    skaters no longer on the roster drop out, and if the last starter is gone the team's most recent starter
    who is on it takes his place. Teams it doesn't list keep the plain projection.
    """
    shots = shots.assign(game_date=pd.to_datetime(shots["game_date"]))
    pg = player_games.assign(game_date=pd.to_datetime(player_games["game_date"]))
    sched = schedule[["game_id", "team", "game_date"]].drop_duplicates().assign(
        game_date=lambda d: pd.to_datetime(d["game_date"]))

    # goalie: last game's starter, valued through his last game before tonight
    starters = starting_goalies(shots).merge(shots[["game_id", "game_date"]].drop_duplicates(), on="game_id")
    proj = _asof_before(sched, starters[["team", "game_date", "goalie_id"]], by="team")
    if available is not None:
        on_roster = set(zip(available["team"], available["player_id"]))
        listed = proj["team"].isin(set(available["team"]))
        gone = listed & ~pd.Series([(tm, g) in on_roster for tm, g in zip(proj["team"], proj["goalie_id"])], index=proj.index)
        here = starters[[(tm, g) in on_roster for tm, g in zip(starters["team"], starters["goalie_id"])]]
        alt = _asof_before(sched, here[["team", "game_date", "goalie_id"]].rename(columns={"goalie_id": "alt"}), by="team")
        proj = proj.merge(alt[["game_id", "team", "alt"]], on=["game_id", "team"], how="left")
        proj.loc[gone.to_numpy(), "goalie_id"] = proj.loc[gone.to_numpy(), "alt"]
        proj = proj.drop(columns="alt")
    gg = (shots.groupby(["game_id", "goalie_id"], as_index=False)
          .agg(shots=("xg", "size"), xg_against=("xg", "sum"), goals_against=("is_goal", "sum"),
               game_date=("game_date", "first")))
    gg["gsax"] = gg["xg_against"] - gg["goals_against"]
    gg = _record_through(gg, "goalie_id", ["gsax", "shots"], GOALIE_WINDOW)
    gg["goalie_gsax"] = gg["gsax_sum"] / (gg["shots_sum"] + GOALIE_SHRINK) * SHOTS_PER_GAME
    has_g = proj["goalie_id"].notna()
    goalie = _asof_before(proj[has_g].astype({"goalie_id": "int64"}),
                          gg[["goalie_id", "game_date", "goalie_gsax"]].astype({"goalie_id": "int64"}), by="goalie_id")

    # skaters: last game's dressed lineup, each valued through his last game before tonight
    ixg = shots.groupby(["game_id", "shooter_id"], as_index=False)["xg"].sum().rename(
        columns={"shooter_id": "player_id", "xg": "ixg"})
    sk = _record_through(pg.merge(ixg, on=["game_id", "player_id"], how="left").fillna({"ixg": 0.0}),
                         "player_id", ["ixg"], SKATER_WINDOW)
    sk["value"] = (sk["ixg_sum"] + SKATER_SHRINK * SKATER_PRIOR) / (sk["n_through"] + SKATER_SHRINK)
    last = _asof_before(sched, pg[["team", "game_date", "game_id"]].drop_duplicates()
                        .rename(columns={"game_id": "last_game"}), by="team").dropna(subset=["last_game"])
    roster = last.astype({"last_game": "int64"}).merge(
        pg[["game_id", "team", "player_id"]].rename(columns={"game_id": "last_game"}), on=["last_game", "team"])
    if available is not None:
        keep = ~roster["team"].isin(set(available["team"])) | pd.Series(
            [(tm, pl) in on_roster for tm, pl in zip(roster["team"], roster["player_id"])], index=roster.index)
        roster = roster[keep]
    roster = _asof_before(roster, sk[["player_id", "game_date", "value"]], by="player_id").fillna({"value": SKATER_PRIOR})
    projected_value = roster.groupby(["game_id", "team"], as_index=False)["value"].sum()

    # the team's usual level: mean of its actual (pre-game valued) lineups over its last TEAM_WINDOW games
    actual = lineup_strength(pg, ixg).merge(pg[["game_id", "team", "game_date"]].drop_duplicates(), on=["game_id", "team"])
    actual = actual.sort_values(["team", "game_date", "game_id"])
    actual["usual"] = actual.groupby("team", sort=False)["lineup_value"].transform(
        lambda s: s.rolling(TEAM_WINDOW, min_periods=1).mean())
    usual = _asof_before(sched, actual[["team", "game_date", "usual"]], by="team")

    out = (usual[["game_id", "team", "usual"]]
           .merge(projected_value, on=["game_id", "team"], how="left")
           .merge(goalie[["game_id", "team", "goalie_gsax"]], on=["game_id", "team"], how="left"))
    out["lineup_delta"] = (out["value"] - out["usual"]).fillna(0.0)
    out["goalie_gsax"] = out["goalie_gsax"].fillna(0.0)
    return out.sort_values(["game_id", "team"])[["game_id", "team", "lineup_delta", "goalie_gsax"]].reset_index(drop=True)


def tonights_lineups(shots: pd.DataFrame, player_games: pd.DataFrame, upcoming: pd.DataFrame,
                     available: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Projected lineup features for upcoming games (game_id, game_date, home_team, away_team), one row per team."""
    schedule = pd.concat([upcoming[["game_id", "game_date", side]].rename(columns={side: "team"})
                          for side in ("home_team", "away_team")], ignore_index=True)
    return projected_lineup_features(shots, player_games, schedule, available=available)
