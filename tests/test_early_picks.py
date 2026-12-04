# ruff: noqa: F811  (fixtures imported from other test modules are used as arguments)
"""Early picks: games up to a week ahead get a provisional pick (pipeline.forecast_ahead -> marts.early_predictions ->
app model_predictions.provisional). They are overwritten each morning, replaced by the official game-day pick, and
never graded: the predictions table (the record) must never receive one."""
import json
import re
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import database
from test_app_predictions import app_db   # noqa: F401  (fixture: empty app DB wired into the app)
from test_backtest import history, model, stack   # noqa: F401  (fixtures: warehouse + saved model + app DB)

REPO = Path(__file__).resolve().parents[1]


class FakeNHL:
    """The /score feed by day: {offset from today: [(game_id, state, home, away)]}. Counts requests per day."""

    def __init__(self, today, schedule):
        from yunopuck.nhl import NHLClient
        self.requests = []
        self.schedule = {(today + pd.Timedelta(days=k)).date().isoformat(): v for k, v in schedule.items()}
        self.client = NHLClient(fetch=self._fetch, min_interval=0)

    def _fetch(self, url, timeout=None):
        day = url.rsplit("/", 1)[-1]
        self.requests.append(day)
        return {"games": [{"id": gid, "gameState": state, "homeTeam": {"abbrev": h}, "awayTeam": {"abbrev": a}}
                          for gid, state, h, a in self.schedule.get(day, [])]}


def _today(history):
    return history["game_date"].max() + pd.Timedelta(days=1)


def _ahead(stack, history, schedule, days=7, today=None):
    from yunopuck.pipeline import forecast_ahead
    wh, artifacts, *_ = stack
    today = today if today is not None else _today(history)
    feed = FakeNHL(today, schedule)
    msg = forecast_ahead(warehouse=wh, artifacts=artifacts, client=feed.client, today=today.date(), days=days)
    return msg, feed


SCHEDULE = {0: [(9001, "FUT", "T01", "T02"), (9002, "PRE", "T03", "T04"), (9003, "LIVE", "T05", "T06"),
                (9004, "FINAL", "T07", "T08")],
            1: [(9011, "FUT", "T01", "T03")],          # T01 plays two days running: fine, one batch per day
            3: [(9031, "FUT", "T05", "T06")]}


def _early(wh):
    con = duckdb.connect(wh, read_only=True)
    try:
        return con.execute("select game_id, game_date, home_win_prob, features, model_version from "
                           "marts.early_predictions order by game_id").df()
    finally:
        con.close()


# ---- forecast_ahead ---------------------------------------------------------------------------------------------

def test_forecast_ahead_predicts_each_day_alone_and_only_unplayed_games(stack, history):
    msg, feed = _ahead(stack, history, SCHEDULE)

    early = _early(stack[0])
    assert list(early["game_id"]) == [9001, 9002, 9011, 9031]            # FUT/PRE only: LIVE and FINAL are left out
    assert early["home_win_prob"].between(0, 1).all()
    assert {"elo_diff"} <= set(json.loads(early["features"].iloc[0]))
    assert msg.startswith("4 early picks")
    assert feed.requests == [(_today(history) + pd.Timedelta(days=k)).date().isoformat() for k in range(8)]   # one /score a day


def test_a_team_playing_two_days_running_gets_a_pick_each_day(stack, history):
    _ahead(stack, history, SCHEDULE)
    assert {9001, 9011} <= set(_early(stack[0])["game_id"])              # T01 on day 0 and day 1


def test_forecast_ahead_replaces_the_table_each_run(stack, history):
    _ahead(stack, history, SCHEDULE)
    _ahead(stack, history, {2: [(9021, "FUT", "T09", "T10")]})

    assert list(_early(stack[0])["game_id"]) == [9021]                   # the old early picks are gone


def test_forecast_ahead_never_touches_the_official_picks(stack, history):
    wh = stack[0]
    con = duckdb.connect(wh)
    con.execute("""create table marts.pick_updates (game_id bigint primary key, home_win_prob double,
                   previous_prob double, reason varchar, features varchar, model_version varchar, updated_at timestamp)""")
    con.execute("insert into marts.pick_updates values (1, 0.4, 0.6, 'r', '{}', 'v', now())")
    before = (con.execute("select * from marts.forward_predictions order by 1").df(),
              con.execute("select * from marts.pick_updates").df())
    con.close()

    _ahead(stack, history, SCHEDULE)
    _ahead(stack, history, {0: [(9001, "FUT", "T01", "T02")]})

    con = duckdb.connect(wh, read_only=True)
    after = (con.execute("select * from marts.forward_predictions order by 1").df(),
             con.execute("select * from marts.pick_updates").df())
    con.close()
    pd.testing.assert_frame_equal(before[0], after[0])
    pd.testing.assert_frame_equal(before[1], after[1])


def test_forecast_ahead_skips_without_a_model(tmp_path):
    from yunopuck.pipeline import forecast_ahead
    assert forecast_ahead(warehouse=str(tmp_path / "wh.duckdb"), artifacts=str(tmp_path / "none")) == \
        "skipped: no win-probability model"


def test_a_dead_schedule_feed_keeps_yesterdays_early_picks(stack, history):
    from yunopuck.nhl import NHLClient
    from yunopuck.pipeline import forecast_ahead
    _ahead(stack, history, SCHEDULE)

    def down(url, timeout=None):
        raise OSError("NHL API down")

    with pytest.raises(OSError):
        forecast_ahead(warehouse=stack[0], artifacts=stack[1], client=NHLClient(fetch=down, min_interval=0),
                       today=_today(history).date())
    assert len(_early(stack[0])) == 4


def test_one_failed_day_only_costs_that_day(stack, history):
    from yunopuck.nhl import NHLClient
    from yunopuck.pipeline import forecast_ahead
    today = _today(history)
    feed = FakeNHL(today, SCHEDULE)
    bad_day = (today + pd.Timedelta(days=1)).date().isoformat()

    def flaky(url, timeout=None):
        if url.endswith(bad_day):
            raise OSError("boom")
        return feed._fetch(url, timeout)

    forecast_ahead(warehouse=stack[0], artifacts=stack[1], client=NHLClient(fetch=flaky, min_interval=0),
                   today=today.date())
    assert list(_early(stack[0])["game_id"]) == [9001, 9002, 9031]


def test_tonights_lineups_project_a_game_days_ahead_like_tonights():
    """forecast_ahead gives a lineup-aware model the same projection forecast does: each team's last starter and
    skaters as of the last game played, however many days ahead the game is."""
    from test_lineup import _dated_shots, _player_games
    from yunopuck.ml.lineup import tonights_lineups

    def project(day):
        upcoming = pd.DataFrame({"game_id": [3], "game_date": [pd.Timestamp(day)], "home_team": ["NJD"],
                                 "away_team": ["NYR"]})
        return tonights_lineups(_dated_shots(), _player_games(), upcoming).set_index("team")

    tonight, in_a_week = project("2025-10-05"), project("2025-10-12")
    assert sorted(in_a_week.index) == ["NJD", "NYR"]
    pd.testing.assert_frame_equal(tonight[["goalie_gsax", "lineup_delta"]], in_a_week[["goalie_gsax", "lineup_delta"]])


# ---- export into the app database ---------------------------------------------------------------------------------

def _export(stack):
    from yunopuck.pipeline import export_predictions
    wh, _, Session, *_ = stack
    return export_predictions(warehouse=wh, session_factory=Session)


def test_export_serves_early_picks_as_provisional(stack, history):
    _ahead(stack, history, SCHEDULE)
    _export(stack)

    s = stack[2]()
    rows = {r.game_id: r for r in s.query(database.ModelPrediction).all()}
    for gid in (9001, 9002, 9011, 9031):
        assert rows[gid].provisional is True and rows[gid].features and rows[gid].home_win_prob > 0
    live = [r for gid, r in rows.items() if gid < 9000]
    assert live and all(r.provisional is False for r in live)             # the official picks stay official
    s.close()


def test_early_picks_never_reach_the_graded_record(stack, history):
    """The predictions table feeds the accuracy tiles and the record page: it must be identical with or without
    early picks, and no early pick may be written to it."""
    _export(stack)
    s = stack[2]()
    before = sorted((p.game_id, p.home_prob, p.is_correct) for p in s.query(database.Prediction).all())
    stats_before = s.query(database.Prediction).count()
    s.close()

    _ahead(stack, history, SCHEDULE)
    _export(stack)
    _export(stack)

    s = stack[2]()
    after = sorted((p.game_id, p.home_prob, p.is_correct) for p in s.query(database.Prediction).all())
    assert after == before and s.query(database.Prediction).count() == stats_before
    assert not {str(g) for g in (9001, 9002, 9011, 9031)} & {p.game_id for p in s.query(database.Prediction).all()}
    s.close()


def test_the_official_pick_replaces_the_early_one(stack, history):
    _ahead(stack, history, SCHEDULE)
    _export(stack)
    con = duckdb.connect(stack[0])
    con.execute("insert into marts.forward_predictions values (9001, ?, 'T01', 'T02', 0.61, 'v_official', now(), '{\"x\": 1}')",
                [_today(history).date()])
    con.close()

    _export(stack)

    s = stack[2]()
    row = s.get(database.ModelPrediction, 9001)
    assert row.provisional is False and row.home_win_prob == pytest.approx(0.61)
    assert row.model_version == "v_official" and json.loads(row.features) == {"x": 1}
    assert s.get(database.ModelPrediction, 9002).provisional is True       # the other games are still early
    # and the official pick is what the record grades, exactly once
    assert [p.home_prob for p in s.query(database.Prediction).filter_by(game_id="9001")] == [61]
    s.close()


def test_an_official_pick_is_never_turned_provisional(stack, history):
    """An early pick for a game that already has its official pick is ignored, in either order."""
    _export(stack)                                                    # the two live games are official
    s = stack[2]()
    gids = [r.game_id for r in s.query(database.ModelPrediction).all()]
    probs = {r.game_id: r.home_win_prob for r in s.query(database.ModelPrediction).all()}
    s.close()
    con = duckdb.connect(stack[0])
    con.execute("""create table marts.early_predictions (game_id bigint primary key, game_date date, home_team varchar,
                   away_team varchar, home_win_prob double, features varchar, context varchar, model_version varchar,
                   predicted_at timestamp)""")
    for gid in gids:
        con.execute("insert into marts.early_predictions values (?, date '2026-01-01', 'T01', 'T02', 0.99, '{}', null, 'early', now())", [gid])
    con.close()

    _export(stack)

    s = stack[2]()
    rows = {r.game_id: r for r in s.query(database.ModelPrediction).all()}
    assert set(rows) == set(gids)
    assert all(r.provisional is False and r.home_win_prob == pytest.approx(probs[g]) for g, r in rows.items())
    s.close()


def test_early_picks_are_refreshed_and_stale_ones_removed(stack, history):
    _ahead(stack, history, SCHEDULE)
    _export(stack)
    _ahead(stack, history, {0: [(9001, "FUT", "T01", "T02")]})            # the other games were postponed
    _export(stack)

    s = stack[2]()
    provisional = {r.game_id for r in s.query(database.ModelPrediction).filter_by(provisional=True)}
    assert provisional == {9001}
    assert s.query(database.ModelPrediction).filter_by(provisional=False).count() == 2    # official picks untouched
    s.close()


def test_a_game_time_update_never_applies_to_an_early_pick(stack, history):
    from yunopuck.ml.forward import record_pick_updates
    _ahead(stack, history, SCHEDULE)
    con = duckdb.connect(stack[0])
    record_pick_updates(con, pd.DataFrame({"game_id": [9001], "home_win_prob": [0.3], "previous_prob": [0.5],
                                           "reason": ["r"], "features": ["{}"]}), model_version="v")
    con.close()
    _export(stack)
    s = stack[2]()
    row = s.get(database.ModelPrediction, 9001)
    assert row.provisional is True and "game-time update" not in row.model_version
    s.close()


# ---- serving --------------------------------------------------------------------------------------------------------

def _model_row(Session, gid, day, home, away, p, provisional):
    s = Session()
    s.add(database.ModelPrediction(game_id=gid, game_date=day, home_team=home, away_team=away, home_win_prob=p,
                                   model_version="test", features="{}", provisional=provisional))
    s.commit()
    s.close()


def test_picks_flag_the_early_ones(app_db):
    import nhl_daily_predictions as app
    _model_row(app_db, 1, "2026-12-08", "New Jersey Devils", "New York Rangers", 0.58, True)
    _model_row(app_db, 2, "2026-12-08", "Boston Bruins", "Toronto Maple Leafs", 0.45, False)

    picks = {p["game_id"]: p for p in TestClient(app.app).get("/api/picks/2026-12-08").json()["picks"]}

    assert picks[1]["provisional"] is True and picks[2]["provisional"] is False


def test_a_settled_pick_is_not_provisional(app_db):
    """If the record already holds a locked pick, that pick counts, whatever the served row says."""
    import nhl_daily_predictions as app
    _model_row(app_db, 1, "2026-12-08", "New Jersey Devils", "New York Rangers", 0.58, True)
    s = app_db()
    s.add(database.Prediction(home_team="New Jersey Devils", away_team="New York Rangers", game_date="2026-12-08",
                              game_id="1", home_prob=60, away_prob=40, confidence=3, predicted_winner="home",
                              analysis_text="", is_locked=True))
    s.commit()
    s.close()

    (pick,) = TestClient(app.app).get("/api/picks/2026-12-08").json()["picks"]

    assert pick["provisional"] is False and pick["home_prob"] == 60


def test_analyzing_an_early_pick_writes_nothing_to_the_record(app_db):
    import nhl_daily_predictions as app
    _model_row(app_db, 1, "2026-12-08", "New Jersey Devils", "New York Rangers", 0.58, True)
    client = TestClient(app.app)

    for _ in range(2):
        r = client.post("/api/analyze", json={"game_id": 1, "home_team": "New Jersey Devils",
                                              "away_team": "New York Rangers", "game_date": "2026-12-08"})
        assert r.status_code == 200 and r.json()["home_prob"] == 58 and r.json()["provisional"] is True
        assert r.json()["is_locked"] is False

    s = app_db()
    assert s.query(database.Prediction).count() == 0                  # never graded
    s.close()
    assert app.prediction_cache.get("New Jersey Devils", "New York Rangers", "2026-12-08") is None   # never cached


def test_an_official_pick_is_still_recorded_when_analyzed(app_db):
    import nhl_daily_predictions as app
    _model_row(app_db, 1, "2026-12-08", "New Jersey Devils", "New York Rangers", 0.58, False)
    r = TestClient(app.app).post("/api/analyze", json={"game_id": 1, "home_team": "New Jersey Devils",
                                                       "away_team": "New York Rangers", "game_date": "2026-12-08"})
    assert r.json()["provisional"] is False
    s = app_db()
    assert s.query(database.Prediction).count() == 1
    s.close()


def test_lock_and_the_result_scraper_only_see_recorded_picks(app_db):
    """Both work on the predictions table: an early pick that was only analyzed is not in it, so neither can
    lock or grade it."""
    import inspect
    import game_result_scraper
    import nhl_daily_predictions as app
    assert "ModelPrediction" not in inspect.getsource(game_result_scraper)
    _model_row(app_db, 1, "2026-12-08", "New Jersey Devils", "New York Rangers", 0.58, True)
    TestClient(app.app).post("/api/analyze", json={"game_id": 1, "game_date": "2026-12-08",
                                                   "home_team": "New Jersey Devils", "away_team": "New York Rangers"})
    s = app_db()
    assert s.query(database.Prediction).filter(database.Prediction.game_date == "2026-12-08").count() == 0
    s.close()
    lock_src = inspect.getsource(app.lock_prediction)
    assert "ModelPrediction" not in lock_src and "db.query(Prediction)" in lock_src


# ---- the page ----------------------------------------------------------------------------------------------------

def test_the_page_config_carries_the_calendar_window(app_db):
    import nhl_daily_predictions as app
    from early_picks import AHEAD_DAYS
    _model_row(app_db, 1, "2026-12-08", "New Jersey Devils", "New York Rangers", 0.58, True)
    s = app_db()
    s.add(database.Prediction(home_team="Boston Bruins", away_team="Toronto Maple Leafs", game_date="2025-10-10",
                              home_prob=60, away_prob=40, confidence=3, predicted_winner="home", analysis_text=""))
    s.commit()
    s.close()

    html = TestClient(app.app).get("/").text

    config = json.loads(re.search(r"window\.YUNOPUCK = (\{.*?\});</script>", html, re.S).group(1))
    assert config["ahead_days"] == AHEAD_DAYS == 7 and config["first_pick_date"] == "2025-10-10"
    assert "Picks and percentages are subject to change until puck drop." in html


def test_the_calendar_has_no_min_without_picks(app_db):
    import nhl_daily_predictions as app
    html = TestClient(app.app).get("/").text
    assert json.loads(re.search(r"window\.YUNOPUCK = (\{.*?\});</script>", html, re.S).group(1))["first_pick_date"] is None


def test_index_js_sets_the_calendar_window_and_the_early_pick_badge():
    js = (REPO / "static" / "js" / "index.js").read_text(encoding="utf-8")
    assert "input.min = cfg.first_pick_date" in js and "cfg.ahead_days" in js and "input.max" in js
    assert ">Early pick</span>" in js and "p.provisional" in js and "early_pick_tip" in js


def test_how_it_works_explains_early_picks(app_db):
    import nhl_daily_predictions as app
    from test_site_pages import SUMMARY
    s = app_db()
    s.add(database.ModelSummary(id=1, payload=json.dumps(SUMMARY), generated_at=SUMMARY["generated_at"]))
    s.commit()
    s.close()
    html = TestClient(app.app).get("/how-it-works").text
    assert "early pick" in html and "made on game day" in html


def test_the_daily_dag_runs_early_picks_before_the_export():
    dag = (REPO / "dags" / "yunopuck_daily.py").read_text(encoding="utf-8")
    assert "score_shots() >> forecast_ahead()" in dag and ">> export_predictions()" in dag
    assert "pipeline.forecast_ahead()" in dag
    picks = (REPO / "dags" / "yunopuck_picks.py").read_text(encoding="utf-8")
    assert "forecast_ahead" not in picks                              # the noon DAG stays the official pick
