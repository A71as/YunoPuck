"""The Tonight page's "Why this pick": a lead sentence naming the biggest factor, then a few labeled bullets with
concrete numbers for both teams. No model citation, no paragraphs."""
import copy
import json

from fastapi.testclient import TestClient

import database
from test_app_predictions import FEATURES, app_db, warehouse  # noqa: F401  (fixtures)

HOME, AWAY = "Edmonton Oilers", "Calgary Flames"

CONTEXT = {
    "home": {"last10": {"w": 7, "l": 2, "otl": 1, "gf": 31, "ga": 24, "n": 10}, "xgf_pct": 56.1, "rest_days": 2,
             "b2b": False, "goalie": {"name": "Skinner", "sv_pct": 0.925, "starts": 15}},
    "away": {"last10": {"w": 4, "l": 5, "otl": 1, "gf": 26, "ga": 30, "n": 10}, "xgf_pct": 47.3, "rest_days": 0,
             "b2b": True, "goalie": {"name": "Vladar", "sv_pct": 0.898, "starts": 15}},
    "h2h": {"this_season": {"home_wins": 1, "away_wins": 1}, "last_season": {"home_wins": 3, "away_wins": 1}},
    "impact": {"goalie": 0.30, "form": 0.12, "xg": 0.08, "rest": 0.20, "elo": 0.05, "lineup": 0.0},
}


def explain(features=None, context=None, home=HOME, away=AWAY):
    from nhl_daily_predictions import explain_prediction
    return explain_prediction(home, away, 62, features if features is not None else FEATURES, context)


def lines(text):
    return [ln for ln in text.split("\n") if ln.strip()]


def test_lead_sentence_names_the_biggest_factor_with_numbers():
    out = lines(explain(context=CONTEXT))
    assert not out[0].startswith("-")
    assert "goal" in out[0].lower() and "Edmonton" in out[0]
    assert ".925" in out[0] and ".898" in out[0]


def test_bullets_are_labeled_factors_with_both_teams_numbers_ranked_by_impact():
    out = lines(explain(context=CONTEXT))
    bullets = [ln for ln in out if ln.startswith("- ")]
    assert 2 <= len(bullets) <= 3
    assert bullets[0].startswith("- **Rest:**")           # next biggest after goaltending (0.20)
    assert "Edmonton on 2 days' rest" in bullets[0] and "Calgary on a back-to-back" in bullets[0]
    assert bullets[1].startswith("- **Recent form:**")
    assert "7-2-1" in bullets[1] and "4-5-1" in bullets[1] and "last 10" in bullets[1]
    assert len(out) == 1 + len(bullets)                    # lead + bullets, no paragraphs


def test_the_goalie_bullet_reads_like_the_brief_when_it_is_not_the_lead():
    ctx = dict(CONTEXT, impact={"goalie": 0.15, "rest": 0.30, "form": 0.2, "xg": 0.0, "elo": 0.0, "lineup": 0.0})
    text = explain(context=ctx)
    assert "- **Goaltending:** Skinner .925 SV% vs Vladar .898 (last 15 starts)" in text


def test_no_model_citation_and_no_win_probability_line():
    text = explain(context=CONTEXT)
    for banned in ("logistic", "metrics.md", "Trained on", "Win probability", "YunoPuck model"):
        assert banned not in text


def test_a_negative_impact_names_the_away_team_as_the_edge():
    """Changed with the user's fix (lead must support the pick): the away goalie edge is still named, as
    "Working against" under a home pick, and leads when the away team is the pick."""
    from nhl_daily_predictions import explain_prediction
    ctx = copy.deepcopy(CONTEXT)
    ctx["impact"] = {"goalie": -0.4, "rest": 0.1, "form": 0.0, "xg": 0.0, "elo": 0.0, "lineup": 0.0}
    ctx["home"]["goalie"], ctx["away"]["goalie"] = ({"name": "Vladar", "sv_pct": 0.898, "starts": 15},
                                                     {"name": "Skinner", "sv_pct": 0.925, "starts": 15})
    home_pick = lines(explain(context=ctx))
    assert home_pick[0].startswith("Edmonton")
    assert any(ln.startswith("- **Working against:** Goaltending favors Calgary") for ln in home_pick)
    away_pick = lines(explain_prediction(HOME, AWAY, 40, FEATURES, ctx))
    assert away_pick[0].startswith("Calgary")


def test_missing_facts_are_left_out_not_invented():
    ctx = {"home": {"last10": CONTEXT["home"]["last10"]}, "away": {"last10": CONTEXT["away"]["last10"]},
           "impact": {"form": 0.2, "goalie": 0.9}}
    text = explain(context=ctx)
    assert "SV%" not in text and "Goaltending" not in text and "7-2-1" in text


def test_head_to_head_is_a_bullet_when_there_is_room():
    ctx = {"home": {"goalie": CONTEXT["home"]["goalie"]}, "away": {"goalie": CONTEXT["away"]["goalie"]},
           "h2h": CONTEXT["h2h"], "impact": {"goalie": 0.5}}
    text = explain(features={}, context=ctx)
    assert "- **Head-to-head:** Edmonton's record vs Calgary: this season 1-1, last season 3-1" in text


def test_older_rows_without_context_fall_back_to_the_model_inputs():
    out = lines(explain(context=None))
    text = "\n".join(out)
    assert "Elo" in text and "xG" in text and "Rest" in text
    assert "metrics.md" not in text and "logistic" not in text
    assert not out[0].startswith("-") and len(out) <= 4
    assert "Edmonton" in text and "Calgary" in text      # place names, not full club names


def test_empty_features_and_no_context_still_says_which_side_the_model_picked():
    text = explain(features={}, context=None)
    assert text.startswith("Edmonton is the model's pick at 62%") and len(lines(text)) == 1


def test_html_is_left_for_the_page_to_escape_but_team_names_pass_through_unchanged():
    text = explain(context=CONTEXT, home="New York Rangers", away="Toronto Maple Leafs")
    assert "Rangers" in text and "Toronto" in text and "Maple Leafs" not in text


def test_context_is_served_through_the_export_and_the_api(warehouse, app_db):      # noqa: F811
    import duckdb
    from yunopuck.pipeline import export_predictions
    con = duckdb.connect(warehouse)
    con.execute("alter table marts.forward_predictions add column context varchar")
    ctx = {"home": CONTEXT["home"], "away": CONTEXT["away"], "impact": dict(CONTEXT["impact"])}
    con.execute("update marts.forward_predictions set context = ?", [json.dumps(ctx)])
    con.close()
    export_predictions(warehouse=warehouse, session_factory=app_db)
    assert json.loads(app_db().query(database.ModelPrediction).one().context)["impact"]["goalie"] == 0.30

    import nhl_daily_predictions as app
    app.prediction_cache.cache.clear()
    data = TestClient(app.app).post("/api/analyze", json={"home_team": "Senators", "away_team": "Devils",
                                                           "game_id": 2026020449}).json()
    assert "SV%" in data["analysis_text"] and "metrics.md" not in data["analysis_text"]
    pick = TestClient(app.app).get("/api/picks/2026-12-03").json()["picks"][0]
    assert "SV%" in pick["analysis"]


def test_lead_supports_the_pick_and_opposing_factors_are_labeled():
    """The preview showed "San Jose has the edge in goal" as the lead of an Islanders pick. The lead is the
    strongest reason FOR the pick; a factor favoring the other team is shown as "Working against"."""
    from nhl_daily_predictions import explain_prediction
    ctx = copy.deepcopy(CONTEXT)
    ctx["impact"] = {"goalie": 0.30, "form": 0.12, "xg": 0.08, "rest": 0.20, "elo": 0.05, "lineup": 0.0}
    out = lines(explain_prediction(HOME, AWAY, 38, FEATURES, ctx))          # the model picks Calgary (away) at 62%
    assert out[0].startswith("Calgary") or "Calgary" in out[0].split(":")[0], out[0]
    against = [ln for ln in out if ln.startswith("- **Working against:**")]
    assert against and "Edmonton" in against[0]
    assert len([ln for ln in out if ln.startswith("- ")]) <= 3


def test_possessive_of_a_plural_team_name():
    from pick_explanation import possessive
    assert possessive("Islanders") == "Islanders'" and possessive("Edmonton") == "Edmonton's"
    from nhl_daily_predictions import explain_prediction
    ctx = copy.deepcopy(CONTEXT)
    out = explain_prediction("New York Islanders", "San Jose Sharks", 57, FEATURES, ctx)
    assert "'s'" not in out and "Islanders's" not in out
