"""The prediction record the site leads with (D27): this season so far, then every season, each next to the simplest
rule there is, "always pick the home team". Built from graded picks only (the app's ``predictions`` table, which the
pipeline syncs and grades), so every number on the Tonight and Record pages comes from one source and adds up.
"""
from collections import defaultdict
from datetime import date
from typing import Dict, Iterable, List, Optional

# The favorite's win chance, in bands; the last band is open-ended.
CALIBRATION_BANDS = [(0.50, 0.55, "50–55%"), (0.55, 0.60, "55–60%"), (0.60, 0.65, "60–65%"),
                     (0.65, 0.70, "65–70%"), (0.70, 1.01, "70%+")]
MIN_TEAM_GAMES = 5
ROLLING_WINDOW = 50    # the rolling line is the share called right over the last 50 games
MIN_ROLLING_GAMES = 20  # no point is drawn before this many games: a handful of games is luck
MIN_MONTH_GAMES = 30   # below this a month is mostly luck: listed in the table, left out of the chart


def season_of(game_date: str) -> int:
    """'2026-01-15' -> 20252026. A season opens in September (preseason) and its final ends by June."""
    year, month = int(game_date[:4]), int(game_date[5:7])
    start = year if month >= 9 else year - 1
    return start * 10000 + start + 1


def season_label(season: int) -> str:
    s = str(season)
    return f"{s[:4]}-{s[6:8]}"


def _stats(rows: List[dict]) -> dict:
    games = len(rows)
    correct = sum(1 for r in rows if r["is_correct"])
    home_wins = sum(1 for r in rows if r["actual_winner"] == "home")
    accuracy, home_rate = correct / games, home_wins / games
    return {"games": games, "correct": correct, "accuracy": accuracy, "home_rate": home_rate,
            "edge": accuracy - home_rate,
            "backtested": sum(1 for r in rows if r.get("backtested")),
            "live": sum(1 for r in rows if not r.get("backtested"))}


def _favorite_prob(r: dict) -> float:
    """The picked side's win chance, 0..1 (probabilities are stored as 0..100)."""
    p = r["home_prob"] if r["predicted_winner"] == "home" else r["away_prob"]
    return float(p) / 100


def _rolling(rows: List[dict]) -> Optional[dict]:
    """Trailing ROLLING_WINDOW-game share called right, and the share the home team won, one point per game day
    (the value after that day's last game). None until there are MIN_ROLLING_GAMES games."""
    ordered = sorted(rows, key=lambda r: r["game_date"])        # stable: same-day games keep their order
    if len(ordered) < MIN_ROLLING_GAMES:
        return None
    points = []
    for i in range(MIN_ROLLING_GAMES - 1, len(ordered)):
        if i + 1 < len(ordered) and ordered[i + 1]["game_date"] == ordered[i]["game_date"]:
            continue
        window = ordered[max(0, i + 1 - ROLLING_WINDOW):i + 1]
        n = len(window)
        points.append({"date": ordered[i]["game_date"], "n": n,
                       "accuracy": sum(1 for r in window if r["is_correct"]) / n,
                       "home_rate": sum(1 for r in window if r["actual_winner"] == "home") / n})
    return {"window": ROLLING_WINDOW, "points": points}


def build_record(rows: Iterable[dict], today: date, min_team_games: int = MIN_TEAM_GAMES) -> Optional[Dict]:
    graded = [r for r in rows if r.get("is_correct") is not None and r.get("actual_winner")]
    if not graded:
        return None

    by_season = defaultdict(list)
    for r in graded:
        by_season[season_of(r["game_date"])].append(r)
    seasons = [dict(season=s, label=season_label(s), **_stats(by_season[s])) for s in sorted(by_season, reverse=True)]
    overall = _stats(graded)

    current = season_of(today.isoformat())
    this = next((s for s in seasons if s["season"] == current), None)
    headline = (dict(this, label=f"{this['label']} so far") if this
                else dict(overall, season=None, label="All graded picks"))

    by_month = defaultdict(list)
    for r in graded:
        by_month[r["game_date"][:7]].append(r)
    months = [{"month": m, "games": len(by_month[m]), "correct": sum(1 for r in by_month[m] if r["is_correct"]),
               "accuracy": sum(1 for r in by_month[m] if r["is_correct"]) / len(by_month[m]),
               "home_rate": sum(1 for r in by_month[m] if r["actual_winner"] == "home") / len(by_month[m]),
               "small": len(by_month[m]) < MIN_MONTH_GAMES}
              for m in sorted(by_month)]

    calibration = []
    for low, high, label in CALIBRATION_BANDS:
        band = [r for r in graded if low <= _favorite_prob(r) < high]
        if band:
            calibration.append({"label": label, "n": len(band), "correct": sum(1 for r in band if r["is_correct"]),
                                "predicted": sum(_favorite_prob(r) for r in band) / len(band),
                                "observed": sum(1 for r in band if r["is_correct"]) / len(band)})

    by_team = defaultdict(lambda: [0, 0])
    for r in graded:
        for team in (r["home_team"], r["away_team"]):
            by_team[team][0] += 1
            by_team[team][1] += bool(r["is_correct"])
    teams = sorted(({"team": t, "games": g, "correct": c, "accuracy": c / g}
                    for t, (g, c) in by_team.items() if g >= min_team_games),
                   key=lambda t: (-t["accuracy"], t["team"]))

    recent = [{"game_date": r["game_date"], "home_team": r["home_team"], "away_team": r["away_team"],
               "pick": r["home_team"] if r["predicted_winner"] == "home" else r["away_team"],
               "pick_prob": _favorite_prob(r), "correct": bool(r["is_correct"]),
               "home_score": r.get("actual_home_score"), "away_score": r.get("actual_away_score")}
              for r in sorted(graded, key=lambda r: r["game_date"], reverse=True)[:10]]

    scope = by_season[headline["season"]] if headline["season"] else graded
    return {"overall": overall, "rolling": _rolling(scope), "headline": headline, "seasons": seasons, "months": months,
            "calibration": calibration, "teams": teams, "recent": recent}
