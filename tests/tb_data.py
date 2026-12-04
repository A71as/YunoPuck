"""Synthetic fixtures for the Trade Block tests. Every name, id and number is invented; no network, no real contracts.

Season 2026-27 (MoneyPuck year 2026). Team NJD: 12 forwards, 6 defensemen, 2 goalies. Team NYR: 3 skaters, 1 goalie.
"""
SKATER_COLS = ["playerId", "season", "name", "team", "position", "situation", "games_played", "icetime", "gameScore",
               "onIce_xGoalsPercentage", "I_F_goals", "I_F_primaryAssists", "I_F_secondaryAssists",
               "OnIce_F_xGoals", "OnIce_A_xGoals"]
GOALIE_COLS = ["playerId", "season", "name", "team", "position", "situation", "games_played", "icetime",
               "xGoals", "goals", "ongoal"]
LINE_COLS = ["lineId", "season", "name", "team", "position", "situation", "games_played", "icetime"]


def csv_text(cols, rows):
    out = [",".join(cols)]
    out += [",".join(str(r[c]) for c in cols) for r in rows]
    return "\n".join(out) + "\n"


def skater(pid, name, team, pos, gp, toi_min, gs, goals, a1, a2, xgf, xga, situation="all", year=2026):
    return dict(playerId=pid, season=year, name=name, team=team, position=pos, situation=situation, games_played=gp,
                icetime=toi_min * 60, gameScore=gs, onIce_xGoalsPercentage=0.5, I_F_goals=goals,
                I_F_primaryAssists=a1, I_F_secondaryAssists=a2, OnIce_F_xGoals=xgf, OnIce_A_xGoals=xga)


def goalie(pid, name, team, gp, toi_min, xg, goals, shots, situation="all", year=2026):
    return dict(playerId=pid, season=year, name=name, team=team, position="G", situation=situation,
                games_played=gp, icetime=toi_min * 60, xGoals=xg, goals=goals, ongoal=shots)


def line(lid, name, team, pos, gp, toi_min, situation="5on5", year=2026):
    return dict(lineId=lid, season=year, name=name, team=team, position=pos, situation=situation,
                games_played=gp, icetime=toi_min * 60)


# 12 forwards on NJD: ids 101..112; the weakest regular (lowest xG+/-60) is 112 "Ned Last".
NJD_F = [(100 + i, f"Fwd{i:02d} NJD", "C" if i % 3 == 1 else ("L" if i % 3 == 2 else "R")) for i in range(1, 12)]
NJD_F.append((112, "Ned Last", "L"))
NJD_D = [(201 + i, f"Def{i} NJD", "D") for i in range(6)]


def skater_rows(year=2026):
    rows = []
    for i, (pid, name, pos) in enumerate(NJD_F):
        # 600 min over 40 games = 15 min per game; the xG difference shrinks with i; Ned Last is negative
        xgf, xga = (20.0 - i * 0.5, 18.0) if pid != 112 else (15.0, 18.0)
        rows.append(skater(pid, name, "NJD", pos, 40, 600, 2.0 + i, 8, 10, 5, xgf, xga, year=year))
        rows.append(skater(pid, name, "NJD", pos, 40, 450, 1.0, 5, 6, 3, xgf * .8, xga * .8, "5on5", year=year))
    for i, (pid, name, pos) in enumerate(NJD_D):
        rows.append(skater(pid, name, "NJD", pos, 40, 800, 1.5, 2, 8, 6, 22.0 - i, 20.0, year=year))
    rows.append(skater(301, "Cara Bee", "NYR", "C", 30, 450, 3.0, 12, 10, 4, 18.0, 12.0, year=year))
    rows.append(skater(302, "Dan Bee", "NYR", "D", 30, 600, 1.0, 1, 5, 4, 12.0, 11.0, year=year))
    # a player traded mid-season appears once per team
    rows.append(skater(303, "Traded Tom", "NJD", "R", 10, 150, 0.5, 2, 1, 1, 4.0, 3.0, year=year))
    rows.append(skater(303, "Traded Tom", "NYR", "R", 20, 300, 1.5, 4, 3, 2, 9.0, 6.0, year=year))
    return rows


def goalie_rows(year=2026):
    return [goalie(401, "Gus NJD", "NJD", 30, 1800, 70.0, 62, 800, year=year),
            goalie(402, "Hal NJD", "NJD", 10, 600, 25.0, 27, 280, year=year),
            goalie(403, "Ivo Bee", "NYR", 30, 1800, 80.0, 70, 790, year=year),
            goalie(401, "Gus NJD", "NJD", 30, 1400, 50.0, 45, 600, "5on5", year=year)]


def line_rows(year=2026):
    f = [NJD_F[i][1] for i in range(12)]
    rows = []
    for n in range(4):
        rows.append(line(f"L{n}", " - ".join(f[n * 3:n * 3 + 3]), "NJD", "line", 40, 300 - n * 50, year=year))
    for n in range(3):
        rows.append(line(f"P{n}", " - ".join([NJD_D[n * 2][1], NJD_D[n * 2 + 1][1]]), "NJD", "pairing", 40,
                         350 - n * 60, year=year))
    rows.append(line("X", " - ".join(f[:3]), "NJD", "line", 40, 999, "4on5", year=year))   # another situation
    return rows


def skaters_csv(year=2026):
    return csv_text(SKATER_COLS, skater_rows(year)).encode()


def goalies_csv(year=2026):
    return csv_text(GOALIE_COLS, goalie_rows(year)).encode()


def lines_csv(year=2026):
    return csv_text(LINE_COLS, line_rows(year)).encode()


def roster_payload(team, year="20262027"):
    """NHL roster snapshot shape (forwards/defensemen/goalies lists), as in tests_fixtures/roster_NJD_20252026.json."""
    def p(pid, first, last, pos, born):
        return {"id": pid, "headshot": f"https://assets.nhle.com/mugs/nhl/{year}/{team}/{pid}.png",
                "firstName": {"default": first}, "lastName": {"default": last}, "sweaterNumber": pid % 100,
                "positionCode": pos, "birthDate": born}
    if team == "NJD":
        fw = [p(pid, name.split()[0], name.split()[1], pos, "1998-05-17") for pid, name, pos in NJD_F]
        df = [p(pid, name.split()[0], name.split()[1], "D", "1995-01-02") for pid, name, _ in NJD_D]
        gl = [p(401, "Gus", "NJD", "G", "1994-03-03"), p(402, "Hal", "NJD", "G", "1999-09-09")]
    else:
        fw = [p(301, "Cara", "Bee", "C", "2000-02-02"), p(303, "Traded", "Tom", "R", "1996-04-04")]
        df = [p(302, "Dan", "Bee", "D", "1997-07-07")]
        gl = [p(403, "Ivo", "Bee", "G", "1996-06-06")]
    return {"forwards": fw, "defensemen": df, "goalies": gl}


class PlayerFiles:
    """Fake fetch for MoneyPuck's skaters/goalies/lines URLs; unknown urls 404."""

    def __init__(self, years=(2026,), fail=None):
        from yunopuck.moneypuck import GOALIES_URL, LINES_URL, SKATERS_URL
        self.files, self.fail, self.calls = {}, fail or {}, []
        for y in years:
            self.files[SKATERS_URL.format(year=y)] = skaters_csv(y)
            self.files[GOALIES_URL.format(year=y)] = goalies_csv(y)
            self.files[LINES_URL.format(year=y)] = lines_csv(y)

    def __call__(self, url, params=None, timeout=None):
        from conftest import http_error
        self.calls.append(url)
        if url in self.fail:
            raise self.fail[url]
        if url not in self.files:
            raise http_error(404)
        return self.files[url]
