"""
The Trade Block page's logic: plain functions over plain dicts (the route in ``site_pages`` loads the rows from the
app database tables the pipeline fills, ``yunopuck.pipeline.export_trade_block``).

Method, in one sentence (also shown on the page): the estimate is the candidate's impact rate minus that of the
team's lowest-impact regular at the same position, times the minutes that regular plays, over a full season.

- Skaters: impact = on-ice xG for minus against, per 60 minutes (MoneyPuck). Minutes = the replaced regular's
  ice time per game, over 82 games.
- Goalies: impact = goals saved above expected per 60 minutes. A tandem goalie plays about 41 games of 60 minutes.
- A "regular" has played at least ``REGULAR_MIN_GP`` games; candidates need as many.
"""
from datetime import date
from typing import Dict, List, Optional

from site_record import season_label
from teams import TEAMS

GAMES_PER_SEASON = 82
GOALIE_TANDEM_GAMES = 41
REGULAR_MIN_GP = 10
FA_WINDOW_SEASONS = 3          # contracts ending this season or in the next two
FIT_ROWS = 10
POSITIONS = ("ALL", "F", "D", "G")

METHOD = ("Estimate, not a forecast: the candidate's impact rate (on-ice xG for minus against per 60 minutes; goals "
          "saved above expected per 60 for goalies) minus that of the team's lowest-impact regular at the same "
          "position, times that regular's minutes, over a full season.")


def age_on(birth_date: Optional[str], today: date) -> Optional[int]:
    try:
        born = date.fromisoformat(str(birth_date))
    except (TypeError, ValueError):
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _next_season(season: int) -> int:
    start = season // 10000 + 1
    return start * 10000 + start + 1


def _impact(p: dict) -> Optional[float]:
    return p["gsax_per60"] if p["position_group"] == "G" else p["xg_diff_per60"]


def _is_regular(p: dict) -> bool:
    return (p.get("games_played") or 0) >= REGULAR_MIN_GP and _impact(p) is not None


def _mate(p: Optional[dict], name: str = "") -> dict:
    return {"id": p["player_id"] if p else None, "name": p["player_name"] if p else name,
            "headshot_url": p["headshot_url"] if p else None, "position": p["position"] if p else None}


def _lines(lines: List[dict], by_id: Dict[int, dict], team: str, line_type: str, limit: int) -> List[dict]:
    mine = sorted((x for x in lines if x["team"] == team and x["line_type"] == line_type), key=lambda x: x["line_rank"])
    out = []
    for x in mine[:limit]:
        members = [_mate(by_id.get(pid), name) for pid, name in zip(x["player_ids"], x["player_names"])]
        out.append({"rank": x["line_rank"], "toi_minutes": x.get("toi_minutes"), "players": members})
    return out


def _goalies(rows: List[dict]) -> List[dict]:
    goalies = sorted((p for p in rows if p["position_group"] == "G" and p.get("games_played")),
                     key=lambda p: -p["games_played"])[:2]
    return [{"id": g["player_id"], "name": g["player_name"], "headshot_url": g["headshot_url"],
             "games_played": g["games_played"], "save_pct": g["save_pct"], "gsax": g["gsax"]} for g in goalies]


def _cap_panel(team: Optional[str], players: List[dict], caps: Dict[int, float], meta: Optional[dict],
               season: Optional[int]) -> dict:
    if not (meta and meta.get("contracts_loaded")) or season is None:
        return {"state": "not_loaded"}
    if team is None:
        return {"state": "pick_team"}
    held = [p for p in players if p.get("contract_team") == team and p.get("cap_hit") is not None
            and (p.get("contract_end_season") or 0) >= season]
    nxt = _next_season(season)
    total = sum(p["cap_hit"] for p in held)
    continuing = sum(p["cap_hit"] for p in held if p["contract_end_season"] > season)
    ceiling, next_ceiling = caps.get(season), caps.get(nxt)
    return {"state": "ok" if ceiling is not None else "no_ceiling", "cap_hit_total": total, "contracts": len(held),
            "ceiling": ceiling, "space": None if ceiling is None else ceiling - total,
            "projected_commitments": continuing, "projected_ceiling": next_ceiling,
            "projected_space": None if next_ceiling is None else next_ceiling - continuing,
            "season_label": season_label(season), "next_season_label": season_label(nxt)}


def _fa_row(p: dict, today: date) -> dict:
    return {"id": p["player_id"], "name": p["player_name"], "headshot_url": p["headshot_url"],
            "position": p["position"], "position_group": p["position_group"], "age": age_on(p["birth_date"], today),
            "team": p["contract_team"] or p["team"], "expiry": p["expiry_status"],
            "expiry_season": p["contract_end_season"], "expiry_season_label": season_label(p["contract_end_season"]),
            "cap_hit": p["cap_hit"], "games_played": p["games_played"], "goals": p["goals"], "assists": p["assists"],
            "points": p["points"], "toi_minutes": p["toi_minutes"], "xg_diff_per60": p["xg_diff_per60"],
            "game_score": p["game_score"], "game_score_per_game": p["game_score_per_game"],
            "save_pct": p["save_pct"], "gsax": p["gsax"], "gsax_per60": p["gsax_per60"]}


def _estimate(candidate: dict, baseline: dict) -> float:
    gap = _impact(candidate) - _impact(baseline)
    if candidate["position_group"] == "G":
        return gap * GOALIE_TANDEM_GAMES                      # per 60 minutes x games of 60 minutes
    minutes_a_game = baseline["toi_minutes"] / baseline["games_played"]
    return gap * minutes_a_game * GAMES_PER_SEASON / 60


def _fit(team: Optional[str], cap: dict, candidates: List[dict], roster: List[dict], today: date) -> dict:
    base = {"method": METHOD, "rows": []}
    if team is None:
        return {**base, "state": "pick_team"}
    if cap["state"] == "not_loaded":
        return {**base, "state": "cap_not_loaded"}
    if cap["state"] == "no_ceiling":
        return {**base, "state": "no_ceiling"}
    baselines = {}
    for group in ("F", "D", "G"):
        regulars = [p for p in roster if p["position_group"] == group and _is_regular(p)]
        if regulars:
            baselines[group] = min(regulars, key=_impact)
    rows = []
    for p in candidates:
        base_player = baselines.get(p["position_group"])
        if (p["team"] == team or p["contract_team"] == team or base_player is None or not _is_regular(p)
                or p["cap_hit"] > cap["space"]):
            continue
        rows.append({**_fa_row(p, today), "replaces": base_player["player_name"],
                     "estimated_goal_diff": _estimate(p, base_player)})
    rows.sort(key=lambda r: -r["estimated_goal_diff"])
    return {**base, "state": "ok" if rows else "no_fit", "rows": rows[:FIT_ROWS], "space": cap["space"]}


def build_trade_block(players: List[dict], lines: List[dict], caps: Dict[int, float], meta: Optional[dict],
                      team: Optional[str], pos: str, today: date) -> dict:
    """Everything the template shows. ``players`` are trade_block_players rows as dicts, ``lines`` the line rows
    with ``player_ids`` / ``player_names`` already decoded, ``caps`` {season: ceiling}."""
    team = team.upper() if team and team.upper() in TEAMS else None
    pos = pos if pos in POSITIONS else "ALL"
    season = (meta or {}).get("season") or max((p["season"] for p in players if p.get("season")), default=None)
    by_id = {p["player_id"]: p for p in players}
    roster = [p for p in players if p["team"] == team] if team else []
    cap = _cap_panel(team, players, caps, meta, season)

    start = (season // 10000) if season else None
    window = [p for p in players if p.get("contract_end_season") and p.get("cap_hit") is not None and start is not None
              and start <= p["contract_end_season"] // 10000 < start + FA_WINDOW_SEASONS]
    window.sort(key=lambda p: (p["contract_end_season"], -p["cap_hit"], p["player_name"]))
    fa = [_fa_row(p, today) for p in window if pos == "ALL" or p["position_group"] == pos]
    cap_loaded = bool(meta and meta.get("contracts_loaded"))

    fit = _fit(team, cap, window, roster, today)
    return {"has_data": bool(players), "season": season, "season_label": season_label(season) if season else None,
            "team": team, "pos": pos, "positions": POSITIONS, "cap_loaded": cap_loaded,
            "forward_lines": _lines(lines, by_id, team, "line", 4) if team else [],
            "pairings": _lines(lines, by_id, team, "pairing", 3) if team else [],
            "goalies": _goalies(roster), "cap": cap, "fa": fa if cap_loaded else [], "fit": fit}
