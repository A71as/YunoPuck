"""Trade Block page logic: pure functions over plain dicts (synthetic data, no database)."""
from datetime import date

import pytest

TODAY = date(2026, 12, 4)
SEASON = 20262027


def P(pid, name, team, group="F", pos=None, gp=40, toi=600.0, xg60=0.0, gs=1.0, cap=None, end=None, status=None,
      contract_team=None, birth="1998-05-17", sv=None, gsax=None, gsax60=None, headshot=True):
    return dict(player_id=pid, player_name=name, team=team, contract_team=contract_team or (team if cap else None),
                position=pos or {"F": "C", "D": "D", "G": "G"}[group], position_group=group,
                headshot_url=f"https://assets.nhle.com/mugs/nhl/20262027/{team}/{pid}.png" if headshot else None,
                birth_date=birth, games_played=gp, toi_minutes=toi, goals=5, assists=7, points=12, xg_diff_per60=xg60,
                game_score=None if gs is None or gp is None else gs * gp, game_score_per_game=gs, save_pct=sv, gsax=gsax, gsax_per60=gsax60,
                cap_hit=cap, contract_end_season=end, expiry_status=status, season=SEASON)


def players():
    return [
        # team NJD: forwards (112 is the weakest regular), one D, two goalies
        P(1, "Alice Fwd", "NJD", xg60=1.0, cap=8_000_000, end=20272028, status="UFA"),
        P(2, "Bob Fwd", "NJD", xg60=0.4, cap=2_000_000, end=20262027, status="RFA"),
        P(3, "Cy Weak", "NJD", xg60=-1.0, toi=800.0, cap=1_000_000, end=20292030, status="UFA"),
        P(4, "Rookie Tiny", "NJD", gp=3, xg60=-9.0, toi=30.0),             # not a regular (3 games)
        P(5, "Dee Def", "NJD", group="D", xg60=0.2, cap=3_000_000, end=20262027, status="UFA"),
        P(6, "Gus Goalie", "NJD", group="G", gp=50, toi=3000.0, sv=0.915, gsax=10.0, gsax60=0.2, cap=4_000_000,
          end=20272028, status="UFA"),
        P(7, "Hal Backup", "NJD", group="G", gp=20, toi=1200.0, sv=0.89, gsax=-10.0, gsax60=-0.5, cap=1_000_000,
          end=20262027, status="RFA"),
        # other teams: free-agent candidates
        P(10, "Star Winger", "NYR", xg60=2.0, toi=900.0, cap=1_500_000, end=20262027, status="UFA", pos="L"),
        P(11, "Pricey Center", "NYR", xg60=3.0, cap=12_000_000, end=20262027, status="UFA"),
        P(12, "Late Expiry", "BOS", xg60=1.5, cap=1_000_000, end=20292030, status="UFA"),        # 4 seasons out
        P(13, "Sharp Goalie", "BOS", group="G", gp=40, toi=2400.0, sv=0.93, gsax=20.0, gsax60=0.5, cap=2_500_000,
          end=20272028, status="UFA"),
        P(14, "Young Def", "BOS", group="D", xg60=0.9, cap=900_000, end=20282029, status="RFA", birth=None),
        P(15, "No Stats Guy", "NYR", group="F", gp=None, toi=None, xg60=None, gs=None, cap=700_000, end=20262027,
          status="RFA", headshot=False),
        P(16, "<b>Evil</b> & Co", "NYR", xg60=0.5, cap=1_000_000, end=20262027, status="UFA"),
    ]


LINES = [
    dict(team="NJD", line_type="line", line_rank=1, player_ids=[1, 2, 3], player_names=["Alice Fwd", "Bob Fwd", "Cy Weak"], toi_minutes=300.0),
    dict(team="NJD", line_type="line", line_rank=2, player_ids=[None, 9], player_names=["Ghost One", "Ghost Two"], toi_minutes=200.0),
    dict(team="NJD", line_type="pairing", line_rank=1, player_ids=[5, None], player_names=["Dee Def", "Mystery"], toi_minutes=350.0),
]
CAPS = {20262027: 100_000_000.0, 20272028: 105_000_000.0}
META = dict(season=SEASON, contracts_loaded=14)


def build(**kw):
    from trade_block import build_trade_block
    args = dict(players=players(), lines=LINES, caps=CAPS, meta=META, team="NJD", pos="ALL", today=TODAY)
    args.update(kw)
    return build_trade_block(**args)


def test_no_data_at_all_is_an_empty_state():
    d = build(players=[], lines=[], caps={}, meta=None)
    assert d["has_data"] is False and d["fa"] == [] and d["forward_lines"] == [] and d["goalies"] == []
    assert d["cap"]["state"] == "not_loaded" and d["fit"]["rows"] == []


def test_unknown_or_missing_team_is_neutral():
    assert build(team=None)["team"] is None
    assert build(team="ZZZ")["team"] is None
    assert build(team="njd")["team"] == "NJD"                    # case-insensitive
    assert build(team=None)["fit"]["state"] == "pick_team"


def test_lines_pairings_and_goalies_for_the_team():
    d = build()
    assert [x["rank"] for x in d["forward_lines"]] == [1, 2] and [x["rank"] for x in d["pairings"]] == [1]
    first = d["forward_lines"][0]
    assert [m["name"] for m in first["players"]] == ["Alice Fwd", "Bob Fwd", "Cy Weak"]
    assert first["players"][0]["headshot_url"].endswith("/1.png") and first["toi_minutes"] == 300.0
    ghost = d["forward_lines"][1]["players"]
    assert [m["name"] for m in ghost] == ["Ghost One", "Ghost Two"] and ghost[0]["headshot_url"] is None
    assert [g["name"] for g in d["goalies"]] == ["Gus Goalie", "Hal Backup"]
    assert d["goalies"][0]["save_pct"] == 0.915 and d["goalies"][0]["gsax"] == 10.0 and d["goalies"][0]["games_played"] == 50


def test_cap_panel_with_contracts():
    cap = build()["cap"]
    assert cap["state"] == "ok"
    assert cap["cap_hit_total"] == 8_000_000 + 2_000_000 + 1_000_000 + 3_000_000 + 4_000_000 + 1_000_000
    assert cap["ceiling"] == 100_000_000 and cap["space"] == 100_000_000 - 19_000_000
    # next season: only contracts that continue (end after 2026-27): Alice, Cy, Gus
    assert cap["projected_commitments"] == 8_000_000 + 1_000_000 + 4_000_000
    assert cap["projected_ceiling"] == 105_000_000 and cap["projected_space"] == 105_000_000 - 13_000_000
    assert cap["season_label"] == "2026-27" and cap["next_season_label"] == "2027-28"


def test_cap_panel_says_not_loaded_when_contracts_are_empty():
    d = build(players=[{**p, "cap_hit": None, "contract_end_season": None, "expiry_status": None, "contract_team": None}
                       for p in players()], meta=dict(season=SEASON, contracts_loaded=0), caps={})
    assert d["cap"]["state"] == "not_loaded" and d["fa"] == []
    assert d["fit"]["state"] == "cap_not_loaded"


def test_cap_ceiling_missing_is_its_own_state():
    cap = build(caps={})["cap"]
    assert cap["state"] == "no_ceiling" and cap["cap_hit_total"] == 19_000_000 and cap["space"] is None


def test_free_agents_are_contracts_ending_within_three_seasons():
    names = [r["name"] for r in build()["fa"]]
    assert "Late Expiry" not in names                     # ends 2029-30: four seasons out
    assert "Cy Weak" not in names                         # ends 2029-30
    assert {"Alice Fwd", "Bob Fwd", "Star Winger", "Young Def", "Sharp Goalie"} <= set(names)
    row = next(r for r in build()["fa"] if r["name"] == "Alice Fwd")
    assert row["expiry"] == "UFA" and row["expiry_season_label"] == "2027-28" and row["cap_hit"] == 8_000_000
    assert row["age"] == 28 and row["xg_diff_per60"] == 1.0 and row["game_score"] == 40.0


def test_free_agent_list_is_sorted_by_expiry_then_cap_hit():
    fa = build()["fa"]
    ends = [r["expiry_season"] for r in fa]
    assert ends == sorted(ends)
    same = [r["cap_hit"] for r in fa if r["expiry_season"] == 20262027]
    assert same == sorted(same, reverse=True)


@pytest.mark.parametrize("pos,expected", [("F", {"Star Winger", "Alice Fwd"}), ("D", {"Young Def", "Dee Def"}),
                                          ("G", {"Sharp Goalie", "Gus Goalie"})])
def test_position_filter(pos, expected):
    d = build(pos=pos)
    assert expected <= {r["name"] for r in d["fa"]} and d["pos"] == pos
    assert {r["position_group"] for r in d["fa"]} == {pos}


def test_bad_position_falls_back_to_all():
    assert build(pos="XYZ")["pos"] == "ALL"


def test_missing_values_stay_none_and_age_is_none_without_a_birth_date():
    fa = {r["name"]: r for r in build()["fa"]}
    assert fa["Young Def"]["age"] is None
    assert fa["No Stats Guy"]["xg_diff_per60"] is None and fa["No Stats Guy"]["headshot_url"] is None


def test_fit_estimates_goal_differential_against_the_weakest_regular():
    fit = build()["fit"]
    assert fit["state"] == "ok"
    by = {r["name"]: r for r in fit["rows"]}
    # Star Winger (+2.0/60) replaces Cy Weak (-1.0/60, 800 min over 40 games = 20 min a game): 3.0 * 20 * 82 / 60
    star = by["Star Winger"]
    assert star["replaces"] == "Cy Weak" and star["estimated_goal_diff"] == pytest.approx(3.0 * 20 * 82 / 60)
    assert "Pricey Center" in by                           # 12M fits the 81M of space
    assert "Rookie Tiny" not in {r["replaces"] for r in fit["rows"]}      # a 3-game player is not a regular


def test_fit_leaves_out_players_who_do_not_fit_the_cap_space():
    # shrink the ceiling so only 5M of space remains: Pricey Center (12M) and Alice-like hits drop out
    fit = build(caps={20262027: 24_000_000.0, 20272028: 105_000_000.0})["fit"]
    names = {r["name"] for r in fit["rows"]}
    assert "Pricey Center" not in names and "Star Winger" in names and "Sharp Goalie" in names
    assert all(r["cap_hit"] <= 5_000_000 for r in fit["rows"])


def test_fit_goalies_use_gsax_per_60_over_a_tandem_share_of_games():
    fit = build()["fit"]
    g = next(r for r in fit["rows"] if r["name"] == "Sharp Goalie")
    assert g["replaces"] == "Hal Backup"
    assert g["estimated_goal_diff"] == pytest.approx((0.5 - -0.5) * 41)      # per-60 gap x 41 games of 60 minutes


def test_fit_excludes_own_players_and_people_without_stats_and_is_sorted():
    fit = build()["fit"]
    names = [r["name"] for r in fit["rows"]]
    assert "Alice Fwd" not in names and "No Stats Guy" not in names
    est = [r["estimated_goal_diff"] for r in fit["rows"]]
    assert est == sorted(est, reverse=True)
    assert "estimate" in fit["method"].lower()


def test_fit_with_no_room_is_an_empty_state():
    fit = build(caps={20262027: 19_500_000.0})["fit"]
    assert fit["state"] == "no_fit" and fit["rows"] == []


def test_fit_without_a_baseline_at_a_position_skips_that_position():
    only_forwards = [p for p in players() if p["team"] != "NJD" or p["position_group"] == "F"]
    fit = build(players=only_forwards)["fit"]
    assert {r["position_group"] for r in fit["rows"]} == {"F"}


def test_age_helper():
    from trade_block import age_on
    assert age_on("2000-12-05", date(2026, 12, 4)) == 25 and age_on("2000-12-04", date(2026, 12, 4)) == 26
    assert age_on(None, TODAY) is None and age_on("garbage", TODAY) is None
