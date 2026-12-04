"""
Win-model audit: baselines and candidate features on season-forward validation folds
(2016-17 … 2024-25). Never reads the 2025-26 test season.

    python scripts/winprob_audit.py .        # after warehouse load, dbt build and out-of-fold xG scoring

Results are logged in plan.md (2026-12-03, win-model audit).
"""
# ruff: noqa: E402  (imports follow the sys.path setup on purpose)
import sys

sys.path[:0] = [sys.argv[1] + "/src", sys.argv[1]]
import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, log_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from yunopuck.ml.winprob import FEATURES as PROD_FEATURES, game_table, load_team_games

FEATURES = [f for f in PROD_FEATURES if f != "elo_diff"]   # the pre-Elo feature set ("current" below)

con = duckdb.connect(sys.argv[1] + "/warehouse/yunopuck.duckdb", read_only=True)
VAL = [20162017, 20172018, 20182019, 20192020, 20212022, 20222023, 20232024, 20242025]
FIRST = 20092010

tg = load_team_games(con)
tg = tg[tg.season < 20252026]                                     # never touch the test season
games = game_table(tg)

# ---------------- extra per-team-game stats from shots ----------------
shots = con.execute("""
    select s.game_id, s.season, s.is_home, s.strength_state, s.goalie_id, s.is_goal, s.is_empty_net, x.xg
    from marts.fct_shot_attempts s join marts.shot_xg x using (game_id, event_id)
    where s.game_type = 2 and s.season < 20252026
""").df()
shots["ev"] = shots.strength_state.isin(["5v5", "4v4", "3v3"])
shots["pp"] = shots.strength_state.isin(["5v4", "5v3", "4v3", "6v4", "6v3"])
g = shots.groupby(["game_id", "is_home"])
side = pd.DataFrame({
    "ev_xg": g.apply(lambda d: d.loc[d.ev, "xg"].sum(), include_groups=False),
    "pp_xg": g.apply(lambda d: d.loc[d.pp, "xg"].sum(), include_groups=False),
}).reset_index()
# goalie facing each side's shots: the most frequent goalie_id among shots *by* that side
gk = (shots.dropna(subset=["goalie_id"]).groupby(["game_id", "is_home", "goalie_id"])
      .agg(n=("xg", "size"), xg_faced=("xg", "sum"), ga=("is_goal", "sum")).reset_index()
      .sort_values("n").groupby(["game_id", "is_home"]).tail(1))
# shots by home side are faced by the away goalie
gk["defending_home"] = ~gk["is_home"]
gk["gsax"] = gk["xg_faced"] - gk["ga"]

home = tg[tg.is_home][["game_id", "team", "game_date", "season"]]
away = tg[~tg.is_home][["game_id", "team"]]


def team_rows():
    rows = []
    for is_home, frame in ((True, home), (False, away)):
        f = frame.merge(side[side.is_home == is_home][["game_id", "ev_xg", "pp_xg"]], on="game_id", how="left")
        opp = side[side.is_home != is_home][["game_id", "ev_xg", "pp_xg"]].rename(
            columns={"ev_xg": "ev_xga", "pp_xg": "pk_xga"})
        f = f.merge(opp, on="game_id", how="left")
        goalie = gk[gk.defending_home == is_home][["game_id", "goalie_id", "gsax", "xg_faced"]]
        f = f.merge(goalie, on="game_id", how="left")
        f["is_home"] = is_home
        rows.append(f)
    out = pd.concat(rows).merge(tg[["game_id", "team", "game_date", "season", "goals_for", "goals_against", "won"]],
                                on=["game_id", "team"], how="left", suffixes=("", "_t"))
    return out


tr = team_rows()
tr["game_date"] = pd.to_datetime(tr["game_date"])
tr = tr.sort_values(["team", "game_date", "game_id"])


def ewm_prior(s, halflife):
    return s.shift(1).ewm(halflife=halflife, min_periods=1).mean()


bt = tr.groupby("team")
for col in ["ev_xg", "ev_xga", "pp_xg", "pk_xga"]:
    tr[f"{col}_ewm"] = bt[col].transform(lambda s: ewm_prior(s, 15))
tr["gd"] = tr["goals_for"] - tr["goals_against"]
tr["gd_ewm"] = bt["gd"].transform(lambda s: ewm_prior(s, 15))
# goalie form: GSAx per 100 xG faced over prior starts (by goalie, across teams), shrunk toward 0
tr = tr.sort_values(["goalie_id", "game_date"])
bg = tr.groupby("goalie_id")
prior_gsax = bg["gsax"].transform(lambda s: s.shift(1).rolling(40, min_periods=1).sum())
prior_xg = bg["xg_faced"].transform(lambda s: s.shift(1).rolling(40, min_periods=1).sum())
tr["goalie_gsax_rate"] = (prior_gsax / (prior_xg + 30)).fillna(0)          # +30 xG of league-average prior
tr["goalie_starts"] = bg.cumcount()

# ---------------- Elo over all seasons from 2005-06 (goals only) ----------------
elo_games = con.execute("""
    select game_id, season, game_date, home_abbrev, away_abbrev, home_score, away_score, went_past_regulation
    from marts.fct_games where game_type = 2 and season < 20252026 order by game_date, game_id
""").df()
K, HFA, CARRY = 6.0, 35.0, 0.7
rating, season_of, elo_rows = {}, {}, []
for r in elo_games.itertuples():
    for t in (r.home_abbrev, r.away_abbrev):
        if season_of.get(t) != r.season:                               # regress toward 1500 each new season
            rating[t] = 1500 + CARRY * (rating.get(t, 1500) - 1500)
            season_of[t] = r.season
    rh, ra = rating[r.home_abbrev], rating[r.away_abbrev]
    p_home = 1 / (1 + 10 ** (-(rh + HFA - ra) / 400))
    elo_rows.append((r.game_id, rh - ra, p_home))
    margin = abs(r.home_score - r.away_score)
    mov = np.log(margin + 1) * (0.5 if r.went_past_regulation else 1.0)
    result = 1.0 if r.home_score > r.away_score else 0.0
    delta = K * (1 + mov) * (result - p_home)
    rating[r.home_abbrev] += delta
    rating[r.away_abbrev] -= delta
elo = pd.DataFrame(elo_rows, columns=["game_id", "elo_diff", "elo_p"])

# ---------------- assemble game-level features ----------------
H = tr[tr.is_home].set_index("game_id")
A = tr[~tr.is_home].set_index("game_id")
G = games.set_index("game_id").join(elo.set_index("game_id")[["elo_p"]], how="left")  # elo_diff comes from game_table
for c in ["ev_xg_ewm", "ev_xga_ewm", "pp_xg_ewm", "pk_xga_ewm", "gd_ewm", "goalie_gsax_rate"]:
    G[f"d_{c}"] = (H[c] - A[c]).reindex(G.index).fillna(0)
G = G[G.season >= FIRST].reset_index()

SETS = {
    "current": FEATURES,
    "+elo": FEATURES + ["elo_diff"],
    "+goalie": FEATURES + ["d_goalie_gsax_rate"],
    "+ev/st xg ewm": FEATURES + ["d_ev_xg_ewm", "d_ev_xga_ewm", "d_pp_xg_ewm", "d_pk_xga_ewm", "d_gd_ewm"],
    "all": FEATURES + ["elo_diff", "d_goalie_gsax_rate", "d_ev_xg_ewm", "d_ev_xga_ewm",
                       "d_pp_xg_ewm", "d_pk_xga_ewm", "d_gd_ewm"],
    "compact": ["elo_diff", "d_goalie_gsax_rate", "d_ev_xg_ewm", "d_ev_xga_ewm", "d_pp_xg_ewm", "d_pk_xga_ewm",
                "home_b2b", "away_b2b"],
}

res = []
for v in VAL:
    tr_ = G[(G.season >= FIRST) & (G.season < v)]
    va = G[G.season == v]
    y = va.home_won.to_numpy()
    rate = tr_.home_won.mean()
    res.append((v, "baseline: home rate", log_loss(y, np.full(len(y), rate)), accuracy_score(y, np.ones(len(y)))))
    res.append((v, "baseline: app formula", log_loss(y, va.heuristic_prob.clip(1e-4, 1 - 1e-4)),
                accuracy_score(y, va.heuristic_prob > 0.5)))
    res.append((v, "baseline: Elo alone", log_loss(y, va.elo_p.clip(1e-4, 1 - 1e-4)), accuracy_score(y, va.elo_p > 0.5)))
    for name, cols in SETS.items():
        m = Pipeline([("s", StandardScaler()), ("c", LogisticRegression(max_iter=2000, C=0.5))]).fit(tr_[cols], tr_.home_won)
        p = m.predict_proba(va[cols])[:, 1]
        res.append((v, name, log_loss(y, p), accuracy_score(y, p > 0.5)))

R = pd.DataFrame(res, columns=["val_season", "model", "log_loss", "accuracy"])
pd.set_option("display.width", 160)
print(R.groupby("model")[["log_loss", "accuracy"]].mean().sort_values("log_loss").round(4))
print()
print(R.pivot(index="model", columns="val_season", values="accuracy").round(3))
