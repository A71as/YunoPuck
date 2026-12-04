"""Backtest: the saved win model replays the held-out 2025-26 season and 2026-27 up to the start of the live
forward test, so the analytics pages have a season of graded picks. Each pick uses only games played before
it (same features as the live forecast), the model never saw those seasons, and every backtested pick is
labelled as such in the app database so the site can say so."""
import json
from pathlib import Path

import duckdb
import joblib
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from test_winprob import synthetic_games

TRAIN, HELD_OUT, LIVE = [20222023, 20232024], 20242025, 20252026     # synthetic stand-ins for D17's split


@pytest.fixture(scope="module")
def history():
    return synthetic_games(seasons=tuple(TRAIN) + (HELD_OUT, LIVE))


@pytest.fixture(scope="module")
def model(history):
    from yunopuck.ml.winprob import train_and_evaluate
    return train_and_evaluate(history, TRAIN, HELD_OUT)["model"]


def _cutoff(history):
    """The live forward test starts halfway through the LIVE season."""
    live_days = history.loc[history["season"] == LIVE, "game_date"].sort_values()
    return live_days.iloc[len(live_days) // 2]


def test_backtest_predicts_played_games_before_the_cutoff(history, model):
    from yunopuck.ml.backtest import backtest_predictions
    cutoff = _cutoff(history)

    preds = backtest_predictions(history, model, train_seasons=TRAIN, seasons=[HELD_OUT, LIVE], before=cutoff)

    games = history[history["is_home"]]
    expected = games[games["season"].isin([HELD_OUT, LIVE]) & (games["game_date"] < cutoff)]
    assert set(preds["game_id"]) == set(expected["game_id"])
    assert preds["home_win_prob"].between(0, 1).all()
    assert {"elo_diff", "diff_xg_for"} <= set(json.loads(preds["features"].iloc[0]))


def test_a_backtested_pick_does_not_see_its_own_or_later_results(history, model):
    """Same probability whether or not the game and everything after it are in the data."""
    from yunopuck.ml.backtest import backtest_predictions
    cutoff = _cutoff(history)
    full = backtest_predictions(history, model, train_seasons=TRAIN, seasons=[LIVE], before=cutoff).set_index("game_id")
    target = full.index[len(full) // 2]
    target_date = history.loc[history["game_id"] == target, "game_date"].iloc[0]

    before_it = (history["game_date"] < target_date) | ((history["game_date"] == target_date) & (history["game_id"] <= target))
    earlier = history[before_it].copy()
    earlier.loc[earlier["game_id"] == target, ["goals_for", "goals_against", "xg_for", "xg_against"]] = float("nan")
    earlier.loc[earlier["game_id"] == target, "won"] = False
    alone = backtest_predictions(earlier, model, train_seasons=TRAIN, seasons=[LIVE], before=cutoff,
                                 played_only=False).set_index("game_id")
    assert alone.loc[target, "home_win_prob"] == pytest.approx(full.loc[target, "home_win_prob"])


def test_backtest_refuses_seasons_the_model_was_trained_on(history, model):
    from yunopuck.ml.backtest import backtest_predictions
    with pytest.raises(ValueError, match="trained on"):
        backtest_predictions(history, model, train_seasons=TRAIN, seasons=[TRAIN[-1], HELD_OUT], before=_cutoff(history))


def test_recorded_backtest_keeps_the_first_run(history, model, tmp_path):
    from yunopuck.ml.backtest import backtest_predictions, record_backtest
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    preds = backtest_predictions(history, model, train_seasons=TRAIN, seasons=[HELD_OUT], before=_cutoff(history))
    assert record_backtest(con, preds, "v1") == len(preds)
    assert record_backtest(con, preds.assign(home_win_prob=0.99), "v2") == 0
    assert con.execute("select count(*) from marts.backtest_predictions where model_version = 'v2'").fetchone()[0] == 0
    con.close()


# ---- pipeline: run it against a warehouse and an artifacts folder, then sync into the app ----------------

@pytest.fixture
def stack(tmp_path, history, model):
    """A warehouse with the marts the pipeline reads, a saved model, and an empty app database."""
    wh = str(tmp_path / "wh.duckdb")
    con = duckdb.connect(wh)
    con.execute("create schema marts")
    tg = history.assign(game_type=2)
    con.register("tg", tg)
    con.execute("""create table marts.fct_team_games as select game_id, season, game_type, game_date, team, opponent,
                   is_home, goals_for, goals_against, won, went_past_regulation from tg""")
    con.execute("create table marts.team_game_xg as select game_id, team, xg_for, xg_against from tg")
    homes = tg[tg["is_home"]]
    con.register("homes", homes)
    con.execute("""create table marts.fct_games as select game_id, season, game_type, game_date,
                   team as home_abbrev, opponent as away_abbrev, goals_for as home_score, goals_against as away_score,
                   case when won then 'home' else 'away' end as winner from homes""")
    cutoff = _cutoff(history)
    live = homes[homes["game_date"] >= cutoff].head(2)
    con.execute("""create table marts.forward_predictions (game_id bigint primary key, game_date date,
                   home_team varchar, away_team varchar, home_win_prob double, model_version varchar,
                   predicted_at timestamp, features varchar)""")
    for g in live.itertuples():
        con.execute("insert into marts.forward_predictions values (?, ?, ?, ?, 0.6, 'v_live', now(), null)",
                    [g.game_id, g.game_date.date(), g.team, g.opponent])
    con.close()

    art = tmp_path / "artifacts" / f"winprob_test_{HELD_OUT}"
    art.mkdir(parents=True)
    joblib.dump(model, art / "model.pkl")
    (art / "metrics.json").write_text(json.dumps({"train_seasons": TRAIN, "test_season": HELD_OUT}))

    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    database.Base.metadata.create_all(engine)
    yield wh, str(tmp_path / "artifacts"), sessionmaker(bind=engine), live, cutoff
    engine.dispose()


def test_pipeline_backtest_stops_where_the_live_forward_test_starts(stack):
    from yunopuck.pipeline import backtest
    wh, artifacts, _, live, cutoff = stack

    backtest(warehouse=wh, artifacts=artifacts, seasons=[HELD_OUT, LIVE])

    con = duckdb.connect(wh, read_only=True)
    last = con.execute("select max(game_date) from marts.backtest_predictions").fetchone()[0]
    overlap = con.execute("""select count(*) from marts.backtest_predictions
                             where game_id in (select game_id from marts.forward_predictions)""").fetchone()[0]
    con.close()
    assert pd.Timestamp(last) < cutoff and overlap == 0


def test_export_puts_backtested_and_live_picks_on_the_analytics_pages(stack):
    """The analytics pages read the app's predictions table: backtested picks arrive graded and labelled,
    live picks arrive as made and are graded once the game is final. Running it twice adds nothing."""
    from yunopuck.pipeline import backtest, export_predictions
    wh, artifacts, Session, live, _ = stack
    backtest(warehouse=wh, artifacts=artifacts, seasons=[HELD_OUT, LIVE])

    export_predictions(warehouse=wh, session_factory=Session)
    export_predictions(warehouse=wh, session_factory=Session)

    s = Session()
    con = duckdb.connect(wh, read_only=True)
    n_backtest = con.execute("select count(*) from marts.backtest_predictions").fetchone()[0]
    con.close()
    rows = s.query(database.Prediction).all()
    backtested = [r for r in rows if r.analysis_text.startswith("Backtested")]
    assert len(backtested) == n_backtest and len(rows) == n_backtest + len(live)
    assert all(r.is_correct is not None and r.is_locked and r.actual_home_score is not None for r in backtested)
    assert all(r.is_correct == (r.predicted_winner == r.actual_winner) for r in backtested)
    assert all(1 <= r.confidence <= 10 and r.home_prob + r.away_prob == 100 for r in rows)

    live_rows = [r for r in rows if not r.analysis_text.startswith("Backtested")]
    assert {r.game_id for r in live_rows} == {str(g) for g in live["game_id"]}
    assert all(r.home_prob == 60 and r.is_correct is not None for r in live_rows)   # these games are final too
    s.close()


def test_export_never_rewrites_a_pick_that_already_exists(stack):
    """A pick shown on the site stays as it was made; the export only adds the result."""
    from yunopuck.pipeline import export_predictions
    wh, _, Session, live, _ = stack
    g = live.iloc[0]
    from teams import canonical_name
    s = Session()
    s.add(database.Prediction(home_team=canonical_name(g.team), away_team=canonical_name(g.opponent),
                              game_date=str(g.game_date.date()), home_prob=30, away_prob=70, confidence=5,
                              predicted_winner="away", analysis_text="made on the site"))
    s.commit()
    s.close()

    export_predictions(warehouse=wh, session_factory=Session)

    s = Session()
    row = s.query(database.Prediction).filter(database.Prediction.analysis_text == "made on the site").one()
    assert row.home_prob == 30 and row.is_correct == ("away" == ("home" if g.won else "away"))
    assert s.query(database.Prediction).count() == len(live)
    s.close()


def test_a_game_time_update_is_served_but_the_first_pick_is_graded(stack):
    """D21: the site shows the updated pick; the accuracy record keeps scoring the early-afternoon one."""
    from yunopuck.ml.forward import record_pick_updates
    from yunopuck.pipeline import export_predictions
    wh, _, Session, live, _ = stack
    gid = int(live.iloc[0]["game_id"])
    export_predictions(warehouse=wh, session_factory=Session)
    con = duckdb.connect(wh)
    up = pd.DataFrame({"game_id": [gid], "home_win_prob": [0.45], "previous_prob": [0.6],
                       "reason": ["starter off tonight's roster"], "features": ["{}"]})
    record_pick_updates(con, up, model_version="v_live")
    record_pick_updates(con, up.assign(home_win_prob=0.42), model_version="v_live")   # latest update wins
    con.close()

    export_predictions(warehouse=wh, session_factory=Session)

    s = Session()
    served = s.query(database.ModelPrediction).filter_by(game_id=gid).one()
    graded = s.query(database.Prediction).filter_by(game_id=str(gid)).one()
    assert served.home_win_prob == 0.42 and "game-time update" in served.model_version
    assert graded.home_prob == 60
    s.close()


def test_repick_skips_a_model_without_lineup_features(stack):
    from yunopuck.pipeline import repick
    wh, artifacts, _, _, _ = stack
    assert repick(warehouse=wh, artifacts=artifacts).startswith("skipped")


def test_picks_name_the_exact_model_that_made_them(stack):
    """Retraining reuses the artifact folder, so the version carries the training time (D23: the forward-test
    record must be splittable by model)."""
    from yunopuck.pipeline import backtest
    wh, artifacts, _, _, _ = stack
    metrics = Path(artifacts) / f"winprob_test_{HELD_OUT}" / "metrics.json"
    metrics.write_text(json.dumps({**json.loads(metrics.read_text()), "trained_at": "2026-12-03T22:18:09+00:00"}))
    backtest(warehouse=wh, artifacts=artifacts, seasons=[HELD_OUT])
    con = duckdb.connect(wh, read_only=True)
    versions = {v for (v,) in con.execute("select distinct model_version from marts.backtest_predictions").fetchall()}
    con.close()
    assert versions == {f"winprob_test_{HELD_OUT}@2026-12-03T22:18:09+00:00"}
