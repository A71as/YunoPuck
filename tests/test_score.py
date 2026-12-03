"""T5.2: score shots with the xG model and total expected goals per team per game."""
import duckdb
import pytest

from test_xg import synthetic_shots


@pytest.fixture
def con(tmp_path):
    shots = synthetic_shots(n_per_season=300, seasons=(20232024, 20242025))
    shots["game_id"] = (shots.index // 60) + 1                        # 60 shots per game
    shots["event_id"] = shots.index + 1
    shots["is_home"] = shots.index % 2 == 0
    shots["game_type"] = 2
    c = duckdb.connect(str(tmp_path / "wh.duckdb"))
    c.execute("create schema marts")
    c.register("shots_df", shots)
    c.execute("create table marts.fct_shot_attempts as select * from shots_df")
    c.execute("""create table marts.fct_games as
                 select distinct game_id, 'NJD' as home_abbrev, 'NYR' as away_abbrev from shots_df""")
    yield c
    c.close()


@pytest.fixture
def model():
    from puckiq.ml.xg import train_and_evaluate
    return train_and_evaluate(synthetic_shots(), [20222023, 20232024], 20242025)["model"]


def test_every_non_empty_net_shot_is_scored(con, model):
    from puckiq.ml.score import score_shots
    n = score_shots(con, model, model_version="test")

    expected = con.execute("select count(*) from marts.fct_shot_attempts where not is_empty_net").fetchone()[0]
    assert n == expected
    assert con.execute("select count(*), min(xg) >= 0, max(xg) <= 1 from marts.shot_xg").fetchone() == (expected, True, True)


def test_team_game_xg_has_two_mirrored_rows_per_game(con, model):
    from puckiq.ml.score import score_shots
    score_shots(con, model, model_version="test")

    games = con.execute("select count(distinct game_id) from marts.fct_games").fetchone()[0]
    assert con.execute("select count(*) from marts.team_game_xg").fetchone()[0] == 2 * games
    mismatch = con.execute("""
        select count(*) from marts.team_game_xg a join marts.team_game_xg b
          on a.game_id = b.game_id and a.team <> b.team
        where abs(a.xg_for - b.xg_against) > 1e-9
    """).fetchone()[0]
    assert mismatch == 0
    home_sum = con.execute("""
        select sum(x.xg) from marts.shot_xg x join marts.fct_shot_attempts s using (game_id, event_id)
        where s.game_id = 1 and s.is_home
    """).fetchone()[0]
    assert con.execute("select xg_for from marts.team_game_xg where game_id = 1 and team = 'NJD'").fetchone()[0] == \
        pytest.approx(home_sum)


def test_rescoring_replaces_instead_of_appending(con, model):
    from puckiq.ml.score import score_shots
    first = score_shots(con, model, model_version="v1")
    score_shots(con, model, model_version="v2")

    assert con.execute("select count(*), min(model_version) from marts.shot_xg").fetchone() == (first, "v2")
