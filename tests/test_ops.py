"""D24: everything that can't be rebuilt from the lake (live picks, model files, the app's picks and grades)
is backed up to the lake (S3 in production) and restored onto a new machine without overwriting anything."""
import duckdb
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from yunopuck.lake import Lake


def _warehouse(path, picks):
    con = duckdb.connect(str(path))
    con.execute("create schema if not exists marts")
    con.execute("""create table marts.forward_predictions (game_id bigint primary key, game_date date, home_team varchar,
                   away_team varchar, home_win_prob double, model_version varchar, predicted_at timestamp, features varchar)""")
    for gid, p in picks:
        con.execute("insert into marts.forward_predictions values (?, '2026-12-03', 'NJD', 'OTT', ?, 'v1', now(), '{}')", [gid, p])
    con.execute("create table marts.ml_metrics (model varchar, test_season integer, metric varchar, value double)")
    con.execute("insert into marts.ml_metrics values ('winprob', 20252026, 'accuracy', 0.538)")
    con.close()
    return str(path)


def _app(path):
    engine = create_engine(f"sqlite:///{path}")
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _artifacts(root, model=b"model-bytes"):
    d = root / "winprob_test_20252026"
    d.mkdir(parents=True)
    (d / "model.pkl").write_bytes(model)
    (d / "metrics.json").write_text('{"lineups": "projected"}')
    return str(root)


@pytest.fixture
def source(tmp_path):
    wh = _warehouse(tmp_path / "src.duckdb", [(1, 0.6), (2, 0.4)])
    app = _app(tmp_path / "src.db")
    s = app()
    s.add(database.ModelPrediction(game_id=1, game_date="2026-12-03", home_team="New Jersey Devils",
                                   away_team="Ottawa Senators", home_win_prob=0.6, model_version="v1", features="{}"))
    s.add(database.User(username="fan", email="fan@example.com", hashed_password="x"))
    s.commit()
    s.close()
    return wh, _artifacts(tmp_path / "src_art"), app, Lake(str(tmp_path / "lake"))


def test_backup_then_restore_rebuilds_a_new_machine(source, tmp_path):
    from yunopuck import ops
    wh, art, app, lake = source
    ops.backup(lake, wh, art, app, stamp="2026-12-03T2300Z")
    new_wh, new_art, new_app = str(tmp_path / "new.duckdb"), tmp_path / "new_art", _app(tmp_path / "new.db")

    report = ops.restore(lake, new_wh, str(new_art), new_app)

    con = duckdb.connect(new_wh, read_only=True)
    assert con.execute("select game_id, home_win_prob from marts.forward_predictions order by 1").fetchall() == [(1, 0.6), (2, 0.4)]
    assert con.execute("select count(*) from marts.ml_metrics").fetchone()[0] == 1
    con.close()
    assert (new_art / "winprob_test_20252026" / "model.pkl").read_bytes() == b"model-bytes"
    s = new_app()
    assert s.query(database.ModelPrediction).one().home_win_prob == 0.6
    assert s.query(database.User).count() == 0          # password hashes never leave the server
    s.close()
    assert report["stamp"] == "2026-12-03T2300Z" and report["warehouse"]["forward_predictions"] == 2


def test_restore_never_overwrites_and_adds_nothing_twice(source, tmp_path):
    from yunopuck import ops
    wh, art, app, lake = source
    ops.backup(lake, wh, art, app, stamp="2026-12-03T2300Z")
    new_wh = _warehouse(tmp_path / "new.duckdb", [(1, 0.99)])          # the new machine already picked game 1
    new_art = _artifacts(tmp_path / "new_art", model=b"newer-model")
    new_app = _app(tmp_path / "new.db")

    first = ops.restore(lake, new_wh, new_art, new_app)
    second = ops.restore(lake, new_wh, new_art, new_app)

    con = duckdb.connect(new_wh, read_only=True)
    assert con.execute("select game_id, home_win_prob from marts.forward_predictions order by 1").fetchall() == [(1, 0.99), (2, 0.4)]
    con.close()
    assert (tmp_path / "new_art" / "winprob_test_20252026" / "model.pkl").read_bytes() == b"newer-model"
    assert "winprob_test_20252026/model.pkl" in first["conflicts"]
    assert second["warehouse"]["forward_predictions"] == 0 and second["app"]["model_predictions"] == 0


def test_latest_points_at_the_newest_backup(source):
    from yunopuck import ops
    wh, art, app, lake = source
    ops.backup(lake, wh, art, app, stamp="2026-12-03T2300Z")
    ops.backup(lake, wh, art, app, stamp="2026-12-04T1000Z")
    assert ops.latest_stamp(lake) == "2026-12-04T1000Z"


def test_model_artifacts_can_live_outside_the_repo(monkeypatch, tmp_path):
    """On the droplet the repo is mounted read-only and model.pkl is git-ignored, so models live in a data volume."""
    from yunopuck import pipeline
    monkeypatch.setenv("YUNOPUCK_ARTIFACTS", str(tmp_path / "models"))
    assert pipeline.artifacts_dir() == str(tmp_path / "models")
    monkeypatch.delenv("YUNOPUCK_ARTIFACTS")
    assert pipeline.artifacts_dir().replace("\\", "/").endswith("ml/artifacts")


def test_pipeline_backup_step_uses_the_configured_lake(source, monkeypatch, tmp_path):
    from yunopuck import ops, pipeline
    wh, art, app, lake = source
    monkeypatch.setenv("YUNOPUCK_LAKE_URL", lake.url)
    monkeypatch.setenv("YUNOPUCK_WAREHOUSE", wh)
    monkeypatch.setenv("YUNOPUCK_ARTIFACTS", art)
    monkeypatch.setattr(database, "SessionLocal", app)
    out = pipeline.backup()
    assert ops.latest_stamp(lake) in out and "2 live picks" in out


def test_sync_lake_copies_only_what_the_destination_lacks(tmp_path):
    """The local lake goes up to S3 once (D24); re-running after an interruption copies only the rest."""
    from yunopuck import ops
    src, dst = Lake(str(tmp_path / "local")), Lake(str(tmp_path / "s3"))
    src.put_bytes("nhl/a.json", b"1")
    src.put_bytes("nhl/b.json", b"22")
    dst.put_bytes("nhl/a.json", b"1")

    first = ops.sync_lake(src, dst)
    src.put_bytes("nhl/b.json", b"333")                    # a corrected file is re-copied
    second = ops.sync_lake(src, dst)

    assert first == {"copied": 1, "skipped": 1, "bytes": 2}
    assert second == {"copied": 1, "skipped": 1, "bytes": 3}
    assert dst.get_text("nhl/b.json") == "333"


def test_game_dates_land_as_ten_characters(source, tmp_path):
    """Live server, 2026-12-04: Postgres refused '2025-10-31 00:00:00' in game_date varchar(10); SQLite never
    checked. Both paths into the app database, restore and export, write YYYY-MM-DD."""
    from yunopuck import ops
    from yunopuck.pipeline import export_predictions
    wh, art, app, lake = source
    s = app()
    s.add(database.Prediction(home_team="New Jersey Devils", away_team="Ottawa Senators", game_date="2025-10-31 00:00:00",
                              home_prob=60, away_prob=40, confidence=5, predicted_winner="home"))
    s.commit()
    s.close()
    con = duckdb.connect(wh)
    con.execute("alter table marts.forward_predictions alter game_date type timestamp")   # how nhl.py writes it
    con.close()
    ops.backup(lake, wh, art, app, stamp="2026-12-04T0400Z")
    new_wh, new_app = str(tmp_path / "new.duckdb"), _app(tmp_path / "new.db")
    ops.restore(lake, new_wh, str(tmp_path / "new_art"), new_app)
    export_predictions(warehouse=new_wh, session_factory=new_app)
    s = new_app()
    dates = {p.game_date for p in s.query(database.Prediction)}      # the restored pick, and the exported one
    assert dates == {"2025-10-31", "2026-12-03"}
    assert {m.game_date for m in s.query(database.ModelPrediction)} == {"2026-12-03"}
    s.close()
