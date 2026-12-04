# YunoPuck

YunoPuck collects NHL game data, keeps one consistent identity for teams and games across sources, and judges **Predictions** against final results.

## Games and teams

**Game**:
One NHL contest between a home and an away **Team** on a **Game date**, identified in the NHL API by a numeric game id (e.g. `2026020437`: season start year, game type, sequence).
_Avoid_: Match, matchup (except in UI copy), event

**Game date**:
The local calendar date a **Game** is scheduled for, always written `YYYY-MM-DD`.
_Avoid_: Start time (that is the UTC timestamp), timestamp

**Season**:
One NHL season, named by both years: `20252026` in NHL API ids and "2025-26" in prose. MoneyPuck files a season under its starting year (`2025`).
_Avoid_: Year

**Team**:
An NHL franchise, identified by its **Team abbreviation**.
_Avoid_: Club, squad

**Team abbreviation**:
The three-letter code that identifies a **Team** across every source (`NJD`, `UTA`). The join key between the NHL API, MoneyPuck and stored **Predictions**.
_Avoid_: Team code, tricode, short name

**Canonical team name**:
The single full name stored for a **Team** ("New Jersey Devils", "Utah Mammoth"), derived from its **Team abbreviation**.
_Avoid_: Display name, full name

**Alias**:
Any other way a source names a **Team** ("Devils", "Mammoth", "Utah Hockey Club", "Montréal Canadiens"); always resolved to a **Team abbreviation** before use.
_Avoid_: Nickname

**Relocation**:
A franchise moving and taking a new **Team abbreviation** (Arizona `ARI` → Utah `UTA`, 2024). Historical data stays under the old abbreviation.
_Avoid_: Rename (a rename keeps the abbreviation, e.g. Utah Hockey Club → Utah Mammoth)

## Players

**Player**:
A person who dressed for at least one **Game**, identified by their NHL player id. The id stays the same through trades, position changes and spelling corrections.
_Avoid_: Skater (excludes goalies), athlete

**Normalized name**:
A **Player**'s name reduced to a join key (lower case, no accents or punctuation) for sources that only name players. It is not an identity: different players can share one (the two Sebastian Ahos), so a name match also needs position, team or season.
_Avoid_: Player key, name id

**Position group**:
Forward (F: centers and wingers), defense (D) or goalie (G).
_Avoid_: Role

## Standings and form

**Record**:
A **Team**'s wins, regulation losses and overtime/shootout losses for the **Season**, written W-L-OTL, as published in the official NHL standings.
_Avoid_: Win-loss, standing

**Last 10**:
The **Record** over a **Team**'s ten most recent **Games**.
_Avoid_: Recent form, L10 (in prose)

## Predictions

**Prediction**:
A stored estimate of which **Team** wins a **Game**, with home and away **Win probabilities** and a confidence from 1 to 10, keyed by home and away **Canonical team names** and **Game date**.
_Avoid_: Pick, forecast, analysis

**Win probability**:
The chance, from 0 to 100, that a given **Team** wins a **Game**; home and away sum to 100.
_Avoid_: Odds, percentage

**Narrative**:
Generated preview text describing a **Game**. A **Narrative** explains numbers; it is not a source of **Win probabilities**.
_Avoid_: Analysis, AI prediction

**Resolution**:
Recording a finished **Game**'s final score and winner on its **Prediction**, which makes the **Prediction** correct or incorrect.
_Avoid_: Settlement, grading

**Lock**:
The point after which a **Prediction** can no longer change: when its **Game** starts, or 30 minutes before.
_Avoid_: Freeze, close

## Shots (planned)

**Shot attempt**:
An unblocked attempt at the net: a goal, a shot on goal, or a missed shot. Blocked shots are excluded because their recorded location is where the block happened.
_Avoid_: Shot (alone), Corsi event

**Expected goals (xG)**:
The probability that a **Shot attempt** becomes a goal, from its location and context; summed over attempts for a **Team** or **Game**.
_Avoid_: Shot quality score

**Strength state**:
The number of skaters each side has on the ice during a **Shot attempt** (e.g. 5v5, 5v4).
_Avoid_: Situation, manpower
