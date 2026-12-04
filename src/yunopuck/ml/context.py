"""
Per-game facts behind each pick, for the Tonight page's "Why this pick".

Everything here is computed from games dated before the game (strictly earlier), so it matches what the model knew.
A fact the warehouse cannot support is left out, never guessed:

- last-10 record (W-L-OTL) and goals for/against, and expected-goals share over the same ten games
- rest days and back-to-backs
- head-to-head this season and last
- the projected starter (the goalie who started the team's last game, as in ``lineup.projected_lineup_features``),
  his name and save percentage over his last 15 starts

Special teams and injuries are not here: the marts keep no penalty or power-play records, and there is no
injury feed.
"""
import json
from typing import Dict, Optional

import duckdb
import pandas as pd

from yunopuck.ml.forward import _season_of
from yunopuck.ml.winprob import model_features

LAST_N = 10
MIN_XG_GAMES = 5
GOALIE_STARTS, MIN_GOALIE_STARTS = 15, 5

# the model's inputs, grouped into the factors the page talks about
FACTOR_FEATURES = {
    "elo": ["elo_diff"],
    "xg": ["diff_xg_for", "diff_xg_against"],
    "form": ["diff_last10", "diff_goal_diff", "diff_points_pct"],
    "rest": ["home_rest", "away_rest", "home_b2b", "away_b2b"],
    "goalie": ["diff_goalie_gsax"],
    "lineup": ["diff_lineup_delta"],
}


def _played_before(tg: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    return tg[(pd.to_datetime(tg["game_date"]) < day) & tg["goals_for"].notna()]


def team_facts(tg: pd.DataFrame, team: str, day: pd.Timestamp) -> dict:
    """Last-10 record, xG share and rest for ``team`` going into ``day``. Empty if it has no earlier games."""
    day = pd.Timestamp(day)
    df = _played_before(tg[tg["team"] == team], day).assign(game_date=lambda d: pd.to_datetime(d["game_date"]))
    df = df.sort_values(["game_date", "game_id"])
    if df.empty:
        return {}
    last = df.tail(LAST_N)
    won = last["won"].astype(bool)
    otl = int((~won & last["went_past_regulation"].astype(bool)).sum())
    out = {"last10": {"w": int(won.sum()), "l": int(len(last) - won.sum() - otl), "otl": otl,
                      "gf": int(last["goals_for"].sum()), "ga": int(last["goals_against"].sum()), "n": int(len(last))}}
    xg = last.dropna(subset=["xg_for", "xg_against"])
    if len(xg) >= MIN_XG_GAMES and (xg["xg_for"].sum() + xg["xg_against"].sum()) > 0:
        out["xgf_pct"] = round(float(100 * xg["xg_for"].sum() / (xg["xg_for"].sum() + xg["xg_against"].sum())), 1)
    previous = df.iloc[-1]
    if _season_of(previous["game_date"]) == _season_of(day):        # no rest figure across the summer
        days = int((day - previous["game_date"]).days) - 1
        out["rest_days"], out["b2b"] = days, days == 0
    return out


def head_to_head(tg: pd.DataFrame, home: str, away: str, day: pd.Timestamp) -> dict:
    """Regular-season meetings before ``day``: wins for tonight's home and away teams, this season and last."""
    day = pd.Timestamp(day)
    df = _played_before(tg[(tg["team"] == home) & (tg["opponent"] == away)], day)
    this = _season_of(day)
    previous = int(f"{this // 10000 - 1}{this // 10000}")
    out = {}
    for key, season in (("this_season", this), ("last_season", previous)):
        games = df[df["season"] == season]
        if len(games):
            wins = int(games["won"].astype(bool).sum())
            out[key] = {"home_wins": wins, "away_wins": int(len(games) - wins)}
    return out


def goalie_facts(goalie_games: Optional[pd.DataFrame], names: Dict[int, str], team: str,
                 day: pd.Timestamp) -> Optional[dict]:
    """The team's projected starter (who started its last game) with his save percentage over his last 15 starts.

    goalie_games: one row per (game_id, team, goalie_id) with game_date, sog (shots on goal faced), goals and
    first_order (sort order of the first shot he faced; the lowest in a game is the starter)."""
    if goalie_games is None or goalie_games.empty:
        return None
    day = pd.Timestamp(day)
    g = goalie_games[(goalie_games["team"] == team)].assign(
        game_date=lambda d: pd.to_datetime(d["game_date"]))
    g = g[g["game_date"] < day]
    if g.empty:
        return None
    starts = g.loc[g.groupby("game_id")["first_order"].idxmin()].sort_values(["game_date", "game_id"])
    goalie_id = starts.iloc[-1]["goalie_id"]
    mine = starts[starts["goalie_id"] == goalie_id].tail(GOALIE_STARTS)
    name = names.get(int(goalie_id))
    shots = float(mine["sog"].sum())
    if len(mine) < MIN_GOALIE_STARTS or not name or shots <= 0:
        return None
    return {"name": name, "sv_pct": round(1 - float(mine["goals"].sum()) / shots, 3), "starts": int(len(mine))}


def factor_impact(model, features: dict) -> Optional[Dict[str, float]]:
    """How far each factor moves this pick toward the home team, in log-odds versus an average game: the model's
    coefficient on the standardized input times the input. None when the model has no coefficients (trees)."""
    steps = getattr(model, "named_steps", None)
    if not steps or "clf" not in steps or "scale" not in steps:
        return None
    names = model_features(model)
    scaler, coef = steps["scale"], steps["clf"].coef_[0]
    contribution = {}
    for i, name in enumerate(names):
        z = (float(features.get(name, scaler.mean_[i])) - scaler.mean_[i]) / scaler.scale_[i]
        contribution[name] = float(coef[i] * z)
    return {factor: round(sum(contribution.get(f, 0.0) for f in cols), 4) for factor, cols in FACTOR_FEATURES.items()}


def build_contexts(preds: pd.DataFrame, history: pd.DataFrame, model, goalie_games: Optional[pd.DataFrame] = None,
                   goalie_names: Optional[Dict[int, str]] = None) -> list:
    """One JSON document per prediction row (same order), for ``marts.forward_predictions.context``."""
    names = goalie_names or {}
    out = []
    for p in preds.itertuples(index=False):
        day = pd.Timestamp(p.game_date)
        ctx = {}
        for side, team in (("home", p.home_team), ("away", p.away_team)):
            facts = team_facts(history, team, day)
            goalie = goalie_facts(goalie_games, names, team, day)
            if goalie:
                facts["goalie"] = goalie
            ctx[side] = facts
        h2h = head_to_head(history, p.home_team, p.away_team, day)
        if h2h:
            ctx["h2h"] = h2h
        ctx["impact"] = factor_impact(model, json.loads(p.features)) if getattr(p, "features", None) else None
        out.append(json.dumps(ctx))
    return out


def load_goalie_inputs(con: duckdb.DuckDBPyConnection):
    """(goalie_games, names) from the marts: shots on goal and goals faced per goalie per regular-season game, and
    each goalie's last name."""
    goalie_games = con.execute("""
        select s.game_id, t.team, s.goalie_id, s.game_date,
               count(*) filter (where s.event_type in ('goal', 'shot-on-goal')) as sog,
               count(*) filter (where s.is_goal) as goals,
               min(s.sort_order) as first_order
        from marts.fct_shot_attempts s
        join marts.fct_team_games t on t.game_id = s.game_id and t.is_home <> s.is_home
        where s.game_type = 2 and not s.is_empty_net and coalesce(s.goalie_id, 0) <> 0
        group by s.game_id, t.team, s.goalie_id, s.game_date
    """).df()
    names = dict(con.execute("select player_id, last_name from marts.dim_players where position_code = 'G'").fetchall())
    return goalie_games, {int(k): v for k, v in names.items()}
