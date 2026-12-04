"""
"Why this pick" text for the Tonight page: one lead sentence naming the factor that moves the pick most, then up to
three short bullets, each a labeled factor with numbers for both teams.

Facts come from the pick's stored ``context`` (built by yunopuck.ml.context from games before puck drop) and its
model inputs (``features``). A factor shows only when its numbers are there and agree with the way the model
leaned on it; otherwise it is left out. Rows from before ``context`` existed fall back to the model inputs.
"""
from typing import Any, Callable, Dict, List, Optional, Tuple

MAX_BULLETS = 3
# order when the pick has no per-factor impact (older rows, or models without coefficients)
FIXED_ORDER = ["goalie", "elo", "xg", "form", "rest", "h2h"]
_TWO_WORD_NICKNAMES = ("Maple Leafs", "Blue Jackets", "Red Wings", "Golden Knights", "Hockey Club")

Factor = Tuple[int, str, str, str]      # (side: +1 home / -1 away / 0 none, lead sentence, bullet label, bullet text)


def place_name(team: str) -> str:
    """'Edmonton Oilers' -> 'Edmonton'; 'Toronto Maple Leafs' -> 'Toronto'; New York teams keep the nickname."""
    if team.startswith("New York "):
        return team[len("New York "):]
    for nick in _TWO_WORD_NICKNAMES:
        if team.endswith(" " + nick):
            return team[: -len(nick) - 1]
    head, _, tail = team.rpartition(" ")
    return head or tail


def possessive(name: str) -> str:
    """'Edmonton' -> "Edmonton's"; 'Islanders' -> "Islanders'"."""
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _sign(x: float, tol: float = 1e-9) -> int:
    return 1 if x > tol else -1 if x < -tol else 0


def _sv(value: float) -> str:
    return f"{value:.3f}".lstrip("0")


def _rest(days: int, b2b: bool) -> str:
    return "a back-to-back" if b2b else ("1 day's rest" if days == 1 else f"{days} days' rest")


def _record(last10: Dict[str, Any]) -> str:
    return f"{last10['w']}-{last10['l']}-{last10['otl']}"


class _Game:
    """Names and orientation helpers: lead and bullets list the favored side first."""

    def __init__(self, home: str, away: str):
        self.name = {1: place_name(home), -1: place_name(away)}

    def first(self, side: int) -> int:
        return side if side else 1


def _goalie(g: _Game, ctx: dict, features: dict) -> Optional[Factor]:
    gh, ga = (ctx.get("home") or {}).get("goalie"), (ctx.get("away") or {}).get("goalie")
    if not gh or not ga:
        return None
    side = _sign(gh["sv_pct"] - ga["sv_pct"], 0.0005)
    if not side:
        return None
    first = g.first(side)
    one, two = (gh, ga) if first == 1 else (ga, gh)
    n = min(gh["starts"], ga["starts"])
    text = f"{one['name']} {_sv(one['sv_pct'])} SV% vs {two['name']} {_sv(two['sv_pct'])} (last {n} starts)"
    return side, f"{g.name[side]} has the edge in goal: {text}.", "Goaltending", text


def _elo(g: _Game, ctx: dict, features: dict) -> Optional[Factor]:
    elo = features.get("elo_diff")
    side = _sign(elo) if elo is not None else 0
    if not side:
        return None
    text = f"{g.name[side]} is rated {abs(elo):.0f} Elo points higher before home ice"
    return side, f"{text}.", "Elo rating", text


def _xg(g: _Game, ctx: dict, features: dict) -> Optional[Factor]:
    xh, xa = (ctx.get("home") or {}).get("xgf_pct"), (ctx.get("away") or {}).get("xgf_pct")
    if xh is not None and xa is not None:
        side = _sign(xh - xa, 0.05)
        if not side:
            return None
        first = g.first(side)
        a, b = (xh, xa) if first == 1 else (xa, xh)
        text = f"{g.name[first]} {a:.1f}% vs {g.name[-first]} {b:.1f}% of expected goals (last 10)"
        return side, f"{g.name[side]} has been creating the better chances: {text}.", "Expected goals", text
    xf, xag = features.get("diff_xg_for"), features.get("diff_xg_against")
    if xf is None or xag is None:
        return None
    side = _sign(xf - xag, 0.005)          # more xG for and less against than the opponent
    if not side:
        return None
    text = (f"{g.name[1]} {xf:+.2f} xG created and {xag:+.2f} allowed per game relative to {g.name[-1]} "
            "(last 20 games)")
    return side, f"{g.name[side]} has been creating the better chances: {text}.", "Expected goals", text


def _form(g: _Game, ctx: dict, features: dict) -> Optional[Factor]:
    lh, la = (ctx.get("home") or {}).get("last10"), (ctx.get("away") or {}).get("last10")
    if not lh or not la:
        return None
    pts = lambda r: (2 * r["w"] + r["otl"]) / max(1, r["n"])        # noqa: E731
    side = _sign(pts(lh) - pts(la), 0.05) or _sign((lh["gf"] - lh["ga"]) / lh["n"] - (la["gf"] - la["ga"]) / la["n"], 0.05)
    if not side:
        return None
    first = g.first(side)
    a, b = (lh, la) if first == 1 else (la, lh)
    n = min(lh["n"], la["n"])
    window = "the last 10" if n >= 10 else f"the last {n}"
    text = (f"{g.name[first]} {_record(a)} ({a['gf'] - a['ga']:+d} goals) vs {g.name[-first]} {_record(b)} "
            f"({b['gf'] - b['ga']:+d}) in {window}")
    return side, f"{g.name[side]} is in better form: {text}.", "Recent form", text


def _rest_facts(ctx: dict, features: dict):
    """(home days, home b2b, away days, away b2b); the context's, else the model inputs'."""
    h, a = ctx.get("home") or {}, ctx.get("away") or {}
    if h.get("rest_days") is not None and a.get("rest_days") is not None:
        return h["rest_days"], bool(h.get("b2b")), a["rest_days"], bool(a.get("b2b"))
    hr, ar = features.get("home_rest"), features.get("away_rest")
    if hr is None or ar is None:
        return None
    return (max(0, int(round(hr)) - 1), bool(features.get("home_b2b")),     # the model counts days between games
            max(0, int(round(ar)) - 1), bool(features.get("away_b2b")))


def _rest_factor(g: _Game, ctx: dict, features: dict) -> Optional[Factor]:
    facts = _rest_facts(ctx, features)
    if not facts:
        return None
    hd, hb, ad, ab = facts
    side = _sign(hd - ad) if (hb == ab) else (-1 if hb else 1)        # a back-to-back is the short end
    if not side:
        return None
    first = g.first(side)
    (d1, b1), (d2, b2) = ((hd, hb), (ad, ab)) if first == 1 else ((ad, ab), (hd, hb))
    text = f"{g.name[first]} on {_rest(d1, b1)}, {g.name[-first]} on {_rest(d2, b2)}"
    return side, f"{g.name[side]} has the rest advantage: {text}.", "Rest", text


def _h2h(g: _Game, ctx: dict, features: dict) -> Optional[Factor]:
    h2h = ctx.get("h2h") or {}
    parts = [f"{label} {s['home_wins']}-{s['away_wins']}" for key, label in (("this_season", "this season"),
             ("last_season", "last season")) for s in [h2h.get(key)] if s]
    if not parts:
        return None
    text = f"{possessive(g.name[1])} record vs {g.name[-1]}: {', '.join(parts)}"
    return 0, "", "Head-to-head", text


FACTORS: Dict[str, Callable[[_Game, dict, dict], Optional[Factor]]] = {
    "goalie": _goalie, "elo": _elo, "xg": _xg, "form": _form, "rest": _rest_factor, "h2h": _h2h}


def explain_pick(home_team: str, away_team: str, features: Optional[Dict[str, Any]],
                 context: Optional[Dict[str, Any]] = None, home_prob: Optional[float] = None) -> str:
    """Lead sentence plus up to three '- **Label:** text' bullets, one per line.

    With ``home_prob`` (0-100) the lead is the strongest factor for the picked team, and the strongest factor for
    the other team, if any, is shown last as "Working against", so the text never argues against its own pick."""
    features, ctx = features or {}, context or {}
    impact = ctx.get("impact") or {}
    game = _Game(home_team, away_team)
    ranked: List[Tuple[float, int, str, Factor]] = []
    for order, (key, build) in enumerate(FACTORS.items()):
        found = build(game, ctx, features)
        if found is None:
            continue
        side = found[0]
        if impact and key in impact and side and _sign(impact[key], 1e-4) not in (0, side):
            continue                         # the numbers point one way, the model leaned the other: don't show it
        score = abs(impact[key]) if impact and key in impact else 0.0
        ranked.append((score, -FIXED_ORDER.index(key), key, found))
    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    if not ranked:
        return ""
    if home_prob is not None:
        return _for_pick(game, ranked, 1 if home_prob >= 50 else -1, max(home_prob, 100 - home_prob))
    lead = next((r for r in ranked if r[3][1]), ranked[0])
    rest = [r for r in ranked if r is not lead][:MAX_BULLETS]
    lines = [lead[3][1] or f"{lead[3][2]}: {lead[3][3]}."]
    lines += [f"- **{r[3][2]}:** {r[3][3]}" for r in rest]
    return "\n".join(lines)


def _for_pick(game: _Game, ranked: list, picked: int, chance: float) -> str:
    support = [r for r in ranked if r[3][0] == picked]
    against = [r for r in ranked if r[3][0] == -picked]
    neutral = [r for r in ranked if r[3][0] == 0]
    lead = next((r for r in support if r[3][1]), None)
    if lead is not None:
        lines = [lead[3][1]]
        support = [r for r in support if r is not lead]
    else:
        lines = [f"{game.name[picked]} is the pick at {chance:.0f}%, even though the factors below lean the other way."]
    room = MAX_BULLETS - (1 if against else 0)
    shown = (support + neutral)[:room]
    lines += [f"- **{r[3][2]}:** {r[3][3]}" for r in shown]
    if against:
        r = against[0]
        lines.append(f"- **Working against:** {r[3][2]} favors {game.name[-picked]}: {r[3][3]}")
    return "\n".join(lines)
