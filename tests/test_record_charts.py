# ruff: noqa: F811
"""Record and How it works rework: rolling accuracy, confidence tiers with counts, range toggle, labeled inputs."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.test_site_pages import SUMMARY, with_summary
from tests.test_site_record import app_db, client, row  # noqa: F401  (fixtures)

REPO = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 4)
START = date(2026, 10, 10)


def season_rows(n=60):
    """n consecutive days of one graded game each; every third pick is wrong, the home team wins every other game."""
    out = []
    for i in range(n):
        day = (START + timedelta(days=i)).isoformat()
        winner = "home" if i % 2 == 0 else "away"
        picked_home = (i % 3 != 0) == (winner == "home")
        out.append(row(day, 60 if picked_home else 40, winner))
    return out


def test_record_has_a_rolling_series_with_the_home_team_reference():
    from site_record import ROLLING_WINDOW, build_record
    rows = season_rows()
    roll = build_record(rows, today=TODAY)["rolling"]
    assert roll["window"] == ROLLING_WINDOW == 50
    pts = roll["points"]
    assert [p["date"] for p in pts] == sorted(p["date"] for p in pts)
    last = pts[-1]
    assert last["date"] == (START + timedelta(days=59)).isoformat() and last["n"] == 50
    last50 = rows[-50:]
    assert last["accuracy"] == pytest.approx(sum(r["is_correct"] for r in last50) / 50)
    assert last["home_rate"] == pytest.approx(sum(r["actual_winner"] == "home" for r in last50) / 50)


def test_no_rolling_series_until_there_are_enough_games():
    from site_record import build_record
    assert build_record(season_rows(5), today=TODAY)["rolling"] is None


def test_rolling_series_covers_the_headline_season_only():
    from site_record import build_record
    old = [row("2025-11-01", 60, "home") for _ in range(30)]
    rec = build_record(old + season_rows(), today=TODAY)
    assert all(p["date"] >= "2026-09-01" for p in rec["rolling"]["points"])


def test_confidence_tiers_carry_game_counts():
    from site_record import build_record
    rows = [row("2026-10-10", 52, "home"), row("2026-10-11", 58, "away"), row("2026-11-01", 75, "home")]
    tiers = {b["label"]: b for b in build_record(rows, today=TODAY)["calibration"]}
    assert tiers["55–60%"]["n"] == 1 and tiers["55–60%"]["correct"] == 0
    assert tiers["70%+"]["n"] == 1 and tiers["70%+"]["correct"] == 1


def test_months_carry_the_home_team_rate_for_the_second_series():
    from site_record import build_record
    rec = build_record([row("2026-10-10", 60, "home"), row("2026-10-11", 60, "away")], today=TODAY)
    assert rec["months"][0]["home_rate"] == pytest.approx(0.5)


def _store(app_db, rows):
    import database
    with app_db() as s:
        for r in rows:
            s.add(database.Prediction(home_team=r["home_team"], away_team=r["away_team"], game_date=r["game_date"],
                                      home_prob=r["home_prob"], away_prob=r["away_prob"], confidence=3,
                                      predicted_winner=r["predicted_winner"], actual_winner=r["actual_winner"],
                                      is_correct=r["is_correct"]))
        s.commit()


def test_record_page_has_the_range_toggle_and_the_embedded_series(client, app_db):
    _store(app_db, season_rows())
    html = client.get("/record").text
    assert 'id="rollingChart"' in html and 'id="tierChart"' in html and 'id="calibrationChart"' in html
    assert re.findall(r'<button[^>]*data-range="([^"]+)"', html) == ["7", "30", "season"]
    assert re.search(r'data-range="season"[^>]*aria-pressed="true"', html)
    assert re.search(r'data-range="7"[^>]*aria-pressed="false"', html)
    assert "Performance by Confidence Level" in html
    data = json.loads(re.search(r'id="recordData">(.*?)</script>', html, re.S).group(1))
    assert data["rolling"]["points"] and data["calibration"][0]["n"] >= 1


def test_record_page_omits_the_rolling_chart_with_too_few_games(client, app_db):
    _store(app_db, season_rows(3))
    html = client.get("/record").text
    assert 'id="rollingChart"' not in html and "data-range=" not in html
    assert 'id="tierChart"' in html


def test_record_js_hides_empty_ranges_and_honors_reduced_motion():
    js = (REPO / "static" / "js" / "record.js").read_text(encoding="utf-8")
    assert "aria-pressed" in js and "hidden" in js and "prefers-reduced-motion" in js
    assert "Perfect calibration" in js and "borderDash" in js


def test_how_it_works_lists_the_model_inputs_with_plain_meanings(client, monkeypatch, tmp_path):
    with_summary(monkeypatch, tmp_path, SUMMARY)
    html = client.get("/how-it-works").text
    block = re.search(r'<dl class="inputs">(.*?)</dl>', html, re.S)
    assert block, "model inputs need a labeled definition list"
    terms = re.findall(r"<dt>(.*?)</dt>", block.group(1))
    assert len(terms) >= 5 and block.group(1).count("<dd>") == len(terms)
    assert "Starting goalie" in terms
    assert len(re.findall(r'<ol class="[^"]*\bmethod\b', html)) == 1                # numbered methodology


def test_how_it_works_copy_is_title_case_and_has_no_alert_talk(client, monkeypatch, tmp_path):
    with_summary(monkeypatch, tmp_path, SUMMARY)
    html = client.get("/how-it-works").text
    assert "stops the run" not in html and "alerts" not in html.lower()
    for heading in ("Model Inputs", "Methodology", "What the Numbers Mean"):
        assert re.search(rf"<h2[^>]*>{heading}</h2>", html), heading
