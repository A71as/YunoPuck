"""Synthetic fixtures for the team view tests. Every number is invented; no network.

Season 2026-27 (MoneyPuck year 2026). Teams: NJD, NYR (both in both sources), MTL (NHL only, spelled "Montréal"),
OTT (MoneyPuck only).
"""
import json

SEASON = "20262027"


def nhl_row(team_id, name, gp, w, losses, otl, gf, ga, pp, pk):
    """Shape of https://api.nhle.com/stats/rest/en/team/summary?cayenneExp=seasonId=...%20and%20gameTypeId=2 (field
    names as the NHL documents them: teamFullName, teamId, gamesPlayed, wins, losses, otLosses, points, ...)."""
    return {"seasonId": int(SEASON), "teamId": team_id, "teamFullName": name, "gamesPlayed": gp, "wins": w,
            "losses": losses, "otLosses": otl, "points": 2 * w + otl, "pointPct": (2 * w + otl) / (2 * gp),
            "goalsFor": gf, "goalsAgainst": ga, "goalsForPerGame": gf / gp, "goalsAgainstPerGame": ga / gp,
            "powerPlayPct": pp, "penaltyKillPct": pk, "winsInRegulation": w - 2, "ties": None}


NHL_SUMMARY = {"data": [nhl_row(1, "New Jersey Devils", 30, 20, 8, 2, 100, 80, 0.25, 0.8),
                        nhl_row(3, "New York Rangers", 30, 15, 12, 3, 90, 95, 21.5, 78.0),   # percent-style values
                        nhl_row(8, "Montréal Canadiens", 29, 12, 14, 3, 85, 99, 0.19, 0.77)],
               "total": 3}

# MoneyPuck's real header repeats "team" (first and fourth column); the loader must cope with that.
MP_COLS = ["team", "season", "name", "team", "position", "situation", "games_played", "xGoalsPercentage",
           "corsiPercentage", "iceTime", "xGoalsFor", "xGoalsAgainst", "goalsFor", "goalsAgainst", "shotAttemptsFor",
           "shotAttemptsAgainst"]


def mp_row(team, situation, gp, xgf, xga, gf, ga, cf, ca, year=2026):
    return [team, year, team, team, "Team Level", situation, gp, 0.5, 0.5, 1000.0, xgf, xga, gf, ga, cf, ca]


MP_ROWS = [mp_row("NJD", "5on5", 30, 60.0, 40.0, 50, 35, 1200, 800),
           mp_row("NJD", "all", 30, 90.0, 80.0, 100, 80, 1900, 1700),
           mp_row("NYR", "5on5", 30, 45.0, 55.0, 40, 45, 1000, 1100),
           mp_row("OTT", "5on5", 30, 50.0, 50.0, 45, 45, 1100, 1100)]


def teams_csv(rows=None, drop=()):
    """The MoneyPuck teams file; ``drop`` removes columns (to test files without shot attempts)."""
    keep = [i for i, c in enumerate(MP_COLS) if c not in drop]
    lines = [",".join(MP_COLS[i] for i in keep)]
    lines += [",".join(str(r[i]) for i in keep) for r in (rows or MP_ROWS)]
    return ("\n".join(lines) + "\n").encode()


class NHLStats:
    """Fake fetch for NHLClient: records urls, returns the team summary payload."""

    def __init__(self, payload=None):
        self.payload, self.calls = payload if payload is not None else NHL_SUMMARY, []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(url)
        return json.loads(json.dumps(self.payload))


def schedule():
    """A club-schedule-season payload, out of order: preseason games, past, upcoming, and a playoff game."""
    def g(gid, day, gtype, home, away, venue="Prudential Center"):
        return {"id": gid, "season": int(SEASON), "gameType": gtype, "gameDate": day,
                "startTimeUTC": f"{day}T00:00:00Z", "venue": {"default": venue},
                "homeTeam": {"id": 1, "abbrev": home, "placeName": {"default": "Home City"},
                             "commonName": {"default": "Home"}},
                "awayTeam": {"id": 2, "abbrev": away, "placeName": {"default": "Away City"},
                             "commonName": {"default": "Away"}}}
    return {"games": [g(1, "2026-12-08", 2, "NJD", "OTT"),
                      g(2, "2026-10-02", 1, "NJD", "NYR"),
                      g(3, "2026-12-05", 1, "NJD", "BOS"),          # a preseason game dated in the window: skipped
                      g(4, "2026-12-03", 2, "NYR", "NJD", "Madison Square Garden"),
                      g(5, "2026-12-06", 2, "TBL", "NJD", "Amalie Arena"),
                      g(6, "2027-04-30", 3, "NJD", "CAR")]}
