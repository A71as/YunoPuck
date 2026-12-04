"""The /trade-block page: rendering, empty and missing-data states, escaping, accessibility."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from test_trade_block_logic import CAPS, LINES, players


@pytest.fixture
def app_db(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.fixture
def client(tmp_path, monkeypatch, app_db):
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(tmp_path / "missing.json"))
    monkeypatch.setenv("YUNOPUCK_TRADE_BLOCK", "live")      # the full page; the default is the work-in-progress notice
    import database
    import nhl_daily_predictions as app

    def db():
        s = app_db()
        try:
            yield s
        finally:
            s.close()

    app.app.dependency_overrides[database.get_db] = db
    yield TestClient(app.app)
    app.app.dependency_overrides.pop(database.get_db, None)


COLUMNS = ("player_id season player_name team contract_team position position_group headshot_url birth_date "
           "games_played toi_minutes goals assists points xg_diff_per60 game_score game_score_per_game save_pct gsax "
           "gsax_per60 cap_hit contract_end_season expiry_status").split()


def seed(app_db, rows=None, contracts_loaded=14, caps=CAPS):
    import database
    with app_db() as s:
        for p in rows if rows is not None else players():
            s.add(database.TradeBlockPlayer(**{k: p[k] for k in COLUMNS}))
        for ln in LINES:
            s.add(database.TradeBlockLine(team=ln["team"], line_type=ln["line_type"], line_rank=ln["line_rank"],
                                          player_ids=json.dumps(ln["player_ids"]), player_names=json.dumps(ln["player_names"]),
                                          toi_minutes=ln["toi_minutes"], games_played=40))
        for season, ceiling in caps.items():
            s.add(database.TradeBlockCap(season=season, cap_ceiling=ceiling))
        s.add(database.TradeBlockMeta(id=1, season=20262027, contracts_loaded=contracts_loaded))
        s.commit()


def test_nav_has_the_link_and_marks_the_page(client):
    html = client.get("/trade-block").text
    assert re.search(r'<a href="/trade-block"\s+aria-current="page">Trade Block</a>', html)
    assert 'href="/trade-block"' in client.get("/").text


def test_empty_database_shows_empty_states_not_errors(client):
    r = client.get("/trade-block?team=NJD")
    assert r.status_code == 200
    assert "Cap data not loaded yet" in r.text
    assert "No player data yet" in r.text
    assert "MoneyPuck.com" in r.text


def test_tables_missing_entirely_still_renders(tmp_path, monkeypatch):
    """An app database that was never migrated (no trade_block tables) is an empty state, not a 500."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    import nhl_daily_predictions as app
    Session = sessionmaker(bind=create_engine(f"sqlite:///{tmp_path / 'bare.db'}", connect_args={"check_same_thread": False}))

    def db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.app.dependency_overrides[database.get_db] = db
    try:
        assert TestClient(app.app).get("/trade-block").status_code == 200
    finally:
        app.app.dependency_overrides.pop(database.get_db, None)


def test_team_selector_is_a_server_form_with_every_team(client, app_db):
    seed(app_db)
    html = client.get("/trade-block?team=NJD").text
    assert re.search(r'<form[^>]*method="get"[^>]*action="/trade-block"', html)
    assert re.search(r'<select[^>]*name="team"', html) and '<option value="NJD" selected>' in html
    assert html.count("<option value=") >= 32
    assert "data-team" in html or "dataset.team" in html          # the visitor's picked team is the default


def test_team_view_shows_lines_goalies_and_cap(client, app_db):
    seed(app_db)
    html = client.get("/trade-block?team=NJD").text
    assert "Forward lines" in html and "Defensive pairings" in html and "Goaltending" in html
    assert "Alice Fwd" in html and "Ghost One" in html and "Gus Goalie" in html
    assert ".915" in html and "+10.0" in html                                    # SV% and GSAx
    assert "$19.0M" in html and "$81.0M" in html and "$92.0M" in html            # cap hit, space, projected space
    assert "Cap data not loaded yet" not in html


def test_no_team_asks_for_one(client, app_db):
    seed(app_db)
    html = client.get("/trade-block").text
    assert "Pick a team" in html and "Forward lines" not in html
    assert "Free agents" in html                                    # the league-wide list needs no team


def test_unknown_team_is_ignored(client, app_db):
    seed(app_db)
    r = client.get("/trade-block?team=<script>alert(1)</script>")
    assert r.status_code == 200 and "<script>alert(1)</script>" not in r.text


def test_contracts_empty_hides_fa_and_fit_and_says_why(client, app_db):
    rows = [{**p, "cap_hit": None, "contract_end_season": None, "expiry_status": None, "contract_team": None}
            for p in players()]
    seed(app_db, rows, contracts_loaded=0, caps={})
    html = client.get("/trade-block?team=NJD").text
    assert "Cap data not loaded yet" in html
    assert "Alice Fwd" in html                                      # lines still show
    assert "data/contracts.csv" in html


def test_free_agent_table_and_position_filter(client, app_db):
    seed(app_db)
    html = client.get("/trade-block?team=NJD").text
    assert "Star Winger" in html and "Sharp Goalie" in html and "Late Expiry" not in html
    d_only = client.get("/trade-block?team=NJD&pos=D").text
    fa = d_only.split('id="free-agents"')[1].split('id="fit"')[0]
    assert "Young Def" in fa and "Star Winger" not in fa
    assert 'aria-current="true"' in d_only                          # the active filter


def test_fit_section_is_labelled_as_an_estimate_with_its_method(client, app_db):
    seed(app_db)
    fit = client.get("/trade-block?team=NJD").text.split('id="fit"')[1]
    assert "Estimate" in fit and "per 60" in fit and "Star Winger" in fit and "Cy Weak" in fit
    assert "goals over a full season" in fit.lower() or "goals per season" in fit.lower()


def test_player_names_are_escaped(client, app_db):
    seed(app_db)
    html = client.get("/trade-block?team=NJD").text
    assert "<b>Evil</b>" not in html and "&lt;b&gt;Evil&lt;/b&gt; &amp; Co" in html


def test_images_have_alt_and_lazy_loading_and_tables_are_accessible(client, app_db):
    seed(app_db)
    html = client.get("/trade-block?team=NJD").text
    imgs = re.findall(r"<img\b[^>]*>", html.split("<main")[1])
    assert imgs and all('alt="' in i and 'loading="lazy"' in i and "width=" in i and "height=" in i for i in imgs)
    assert any("assets.nhle.com/mugs" in i for i in imgs)
    for table in re.findall(r"<table\b.*?</table>", html, flags=re.S):
        assert "<caption" in table and 'scope="col"' in table
    assert "<h1" in html


def test_missing_values_render_as_dashes_not_none(client, app_db):
    seed(app_db)
    html = client.get("/trade-block?team=NJD").text
    body = html.split("<main")[1]
    assert "None" not in body and "NaN" not in body and "nan" not in re.sub(r"[A-Za-z]nan|nan[A-Za-z]", "", body)
