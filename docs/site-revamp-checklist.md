# YunoPuck site revamp: checklist

Three parts: a hockey-inspired UI, a new "Our Model" page, and team logos in place of emoji.
Written 2026-12-03 from the current code (`nhl_html.py`, `analytics_html.py`, `nhl_daily_predictions.py`) and `metrics.md`.

**Effort:** S = half a day or less · M = 1–2 days · L = 3 days or more.
**Priority:** High = needed for the revamp to ship · Medium = makes it good · Low = nice to have.

## Assumptions

1. **The stack stays as it is.** FastAPI renders the pages, and the HTML, CSS and JS live in Python strings in `nhl_html.py` (`/`) and `analytics_html.py` (`/analytics`). The JS is vanilla, and Chart.js loads from a CDN. I'd move these into Jinja2 templates with one static CSS file, and add no SPA framework and no build step. That's the fastest, most performant route for three pages. React/Vite only makes sense if the app grows a lot.
2. **Dark first.** "Rink boards at night" for the base, with light "ice" surfaces for content that needs reading. One theme to start; a light/dark toggle is Low.
3. **Numbers come from the pipeline, not from copy.** The model page reads `marts.ml_metrics` and the forward test at render time (or from a JSON file the export step writes), so it can never claim something `metrics.md` doesn't show. This is the plan's own rule for the resume, applied to the site.
4. **Logos come from the NHL's own CDN** (`assets.nhle.com`), whose URLs already arrive in the API payloads we land. That depends on your answer to the licensing question below.
5. **Recruiters can't see any of this until the site is deployed** (T0.9, waiting on you). Part of the order below depends on when that happens.

## What the code looks like today (the starting point)

- **Apple tokens, copied into both pages:** `--bg-primary #f5f5f7`, `--accent #0071e3`, an `-apple-system`/"SF Pro" font stack, 18 px radii, `backdrop-filter: blur(20px)` frosted cards (20 uses in analytics), soft shadows. There's one breakpoint (768 px) and no `prefers-reduced-motion`.
- **Emoji:** 74 in `nhl_html.py`. That's 33 teams × 2 name keys in a `teamEmojis` map, plus 🏒 as the site logo, plus 📊. Another 9 in `analytics_html.py` work as UI icons (📊🔥❄🏠✈➖🏒). The map is keyed by **display name**, not abbreviation: the Sabres and the Golden Knights share ⚔️, there's no key for "Montréal", and anything unmatched falls back to 🏒. The games API already returns `home_abbrev`/`away_abbrev`.
- **Copy and state bugs** (already logged in `plan.md`): the button still says "Get AI Prediction" (GPT-4o is gone), and a game that hasn't been predicted yet shows a red "Prediction Error".
- **Chart.js loads unpinned** (`cdn.jsdelivr.net/npm/chart.js`, meaning whatever is latest) with no integrity hash. A major release can break the charts.

---

## Part 1: UI revamp

### Direction

Scoreboard, not showroom. Dense, high-contrast data on dark "boards", condensed display type, rink markings as the graphic language, and a single goal-light red that means "act" or "score". The energy comes from type, contrast and short, purposeful motion, not from photos or heavy effects.

| Area | From (now) | To |
|---|---|---|
| Color | Light grey, Apple blue, frosted glass | Dark navy "boards", ice white, goal-light red for actions and goals, blue-line blue for links and focus |
| Type | SF Pro / system | Condensed display (Barlow Condensed 700/800 or Oswald, both OFL, self-hosted) for headings and scores; Inter for body text; tabular numbers for every stat |
| Spacing / layout | Airy, 18 px radii | 8 px grid, denser scoreboard layout, 2–6 px radii or one clipped corner, 1200 px max width |
| Icons | Emoji | One SVG set (Lucide, ISC license) plus 3–4 custom hockey glyphs (puck, net, stick, goal light) |
| Imagery / texture | None, frosted blur | Rink lines (center red line, blue lines, faceoff circle) as inline SVG at 4–6 % opacity; a faint ice-scratch texture. No game photos (they belong to the NHL/Getty) |
| Motion | `all 0.3s` on everything | 150–250 ms on specific properties; probability bars fill on load; goal "pulse" on live scores; everything off under reduced motion |
| Components | Pill buttons, glass cards | Solid angular buttons, matchup cards with logos, split "rink" probability bar, sticky dark nav with a blue-line underline on the active page |

### Proposed palette (contrast measured, WCAG 2.1)

| Token | Hex | Used for | Contrast |
|---|---|---|---|
| `--boards` (page background) | `#0B1622` | base | — |
| `--surface` (cards) | `#152536` | cards, nav | ice text on it 14.5:1 |
| `--ice` (text, light sections) | `#F4F7FA` | body text on dark; light sections | 17.0:1 on boards |
| `--muted` | `#9AA8BA` | secondary text | 7.5:1 on boards, 6.4:1 on surface |
| `--goal-red` | `#E4002B` | primary buttons, goals, "live" | **3.8:1 on boards: fails for normal text**, OK for large text and shapes; white text on it 4.9:1 |
| `--goal-red-text` | `#FF5468` | red *text* on dark | 5.8:1 |
| `--blue-line` | `#0057B8` | fills, light sections | **2.7:1 on boards: never use it for text or focus on dark** |
| `--blue-line-light` | `#4DA3FF` | links, focus ring on dark | 6.9:1 |

Today's tokens for comparison: the accent `#0071e3` on `#f5f5f7` is 4.3:1, which already fails AA for small text.

### High

| # | Task | Effort | Depends on |
|---|---|---|---|
| 1.1 | Move both pages from Python strings to Jinja2 templates plus `static/css/tokens.css` and `static/css/app.css`. The tokens are duplicated today. Keep the routes and JS behavior the same; add a test that both routes render. | M | — |
| 1.2 | Define the tokens: the palette above, spacing scale (4/8/12/16/24/32/48), radii, shadows (mostly none on dark), z-index, motion durations. | S | Q1 (brand direction) |
| 1.3 | Typography: self-host 2 font files as subset woff2 (display + Inter variable), `font-display: swap`, a type scale (body 16 px minimum, labels 13 px minimum), `font-variant-numeric: tabular-nums` on scores and percentages, uppercase only for short labels with +0.04em tracking. | S | 1.1 |
| 1.4 | Components: buttons (primary red, secondary outline, 44 px minimum height, focus ring in `--blue-line-light`); game card (away logo – "VS"/score – home logo, the split probability bar labelled with team names *and* percentages, a lock badge once locked); sticky nav with active state; stat tile. | M | 1.2, 1.3, 3.3 |
| 1.5 | Fix the logged copy and state bugs: "Get AI Prediction" becomes "Model prediction"; a game that hasn't been predicted shows a neutral "Prediction posts before puck drop", not a red error. | S | — |
| 1.6 | Accessibility baseline: the contrast rules above; `prefers-reduced-motion` turns off fills, pulses and hover lifts; visible `:focus-visible` everywhere; win/loss shown by text or icon, not color alone; logos get alt text (screen readers read today's 😈 as "smiling face with horns"). | S | 1.2 |

### Medium

| # | Task | Effort | Depends on |
|---|---|---|---|
| 1.7 | Rink texture: one inline SVG (lines and a faceoff circle) for the hero and page headers at low opacity, plus a tiny tiled noise for ice. Under 5 KB total, no raster photos. Drop `backdrop-filter`, which costs GPU time on long lists. | S | 1.2 |
| 1.8 | Icons: replace the 9 UI emoji and the 🏒 site logo with an inline SVG sprite (Lucide plus custom puck, net and goal-light glyphs), `aria-hidden` when next to text. | S | 1.1 |
| 1.9 | Motion: transitions on `transform`/`opacity`/`background-color` only (not `all`); probability bar fills over 400 ms on load; card hover lift of 2 px; a "goal" pulse on live-score changes; no parallax, no scroll-jacking. | S | 1.4, 1.6 |
| 1.10 | Layout: 12-column grid, 1200 px max; game cards in an auto-fill grid (min 320 px); breakpoints at 480, 768 and 1024 px (only 768 exists today); denser rows on desktop. | M | 1.4 |
| 1.11 | Chart.js theme for `/analytics` (dark grid, tabular ticks, team colors); **pin the version** and add an SRI hash or self-host it. | S | 1.2 |

### Low

| # | Task | Effort | Depends on |
|---|---|---|---|
| 1.12 | Per-team accents: the game detail view takes the home team's primary color (by abbreviation in `teams.py`), with a contrast guard that falls back to neutral. | M | 1.4, Q3 |
| 1.13 | Light/dark toggle (respects `prefers-color-scheme`, remembers the choice). | M | 1.2 |
| 1.14 | Performance budget: Lighthouse ≥ 90 on mobile, fonts ≤ ~80 KB, CLS ≈ 0 (fixed logo boxes), no render-blocking third-party scripts. | S | everything above |

---

## Part 2: New "Our Model" page (`/model`)

### Content rule

The xG model is the strong result. On the held-out 2025-26 season its log loss is 0.218 against 0.249 for the baseline (12 % better), AUC is 0.766, and it predicts 7,904 goals against 7,578 actual. The win model is honest but modest: 53.5 % accuracy against 52.9 % for a simple rule, AUC 0.564. A single hockey game is close to a coin flip, so that's normal. **Lead with the pipeline and xG. Show the win model with its baselines. Make the live forward test (predictions locked before puck drop) the integrity story.** Never show a win-model number without its baseline next to it.

### High

| # | Task | Effort | Depends on |
|---|---|---|---|
| 2.1 | Data for the page: the app only reads the app DB, but the metrics live in DuckDB (`marts.ml_metrics`, `marts.forward_predictions`). The export step writes a `model_summary.json` (or table) with headline numbers, baselines, calibration bins and the forward-test record. `/api/model/summary` serves it. Test that the page's numbers equal `ml_metrics`. | M | Q6; T4.5 would make this a served table |
| 2.2 | Route, template and nav link; page skeleton (hero, how it works, deep dive, CTAs) on Part 1's components. | S | 1.1–1.4 |
| 2.3 | Hero: one-sentence purpose ("YunoPuck turns every NHL game since 2005 into tested data, then predicts games before they start and grades itself in public"); 3 stat tiles: **24,880 games / 1.7M shots**, **xG 12 % better than baseline**, **N games predicted before puck drop, X % correct** (live). | S | 2.1, Q4 |
| 2.4 | "How it works" in plain language: 4 steps with icons. Collect every game → check and clean it (6 automated checks, 37 data tests) → learn what makes a shot dangerous → predict each game before it starts, then compare with the result. Reading level around grade 8, no jargon without a definition. | S | 2.2 |
| 2.5 | "What the numbers mean": why 53 % is meaningful in hockey, what the baselines are, and what the model doesn't know (injuries, starting goalies day-of). | S | 2.1 |

### Medium

| # | Task | Effort | Depends on |
|---|---|---|---|
| 2.6 | Technical deep dive (tabs or disclosures, closed by default so recruiters aren't buried): **Data** (NHL API play-by-play 2005-06 onward, MoneyPuck cross-check, lake → DuckDB → dbt, DQ checks); **Features** (shot distance, angle, type, strength state, rebounds; win model: Elo, xG form, rest); **Training** (season-forward cross-validation, 2025-26 held out and never tuned on, out-of-fold xG so no leakage, GPU XGBoost depth 3 / lr 0.05 / 600 trees); **Evaluation** (log loss, Brier, AUC, calibration, a baselines table). | M | 2.1, Q5 |
| 2.7 | Visualizations (Chart.js plus inline SVG, data precomputed, no heavy libraries): **(a)** pipeline diagram, a static SVG from the mermaid in `docs/architecture.md` (don't load mermaid.js at runtime) · **(b)** xG calibration chart (predicted vs actual goal rate per bin) · **(c)** shot map: rink SVG with binned goal probability from `fct_shot_attempts` (precomputed grid as JSON) · **(d)** xG vs actual goals per season (bars) · **(e)** forward-test running accuracy against 50 % and the home-team baseline · **(f)** the last 5 locked predictions with outcomes. Each chart gets a text summary for screen readers. | M (a, d, f: S; b, c, e: M) | 2.1, 1.11 |
| 2.8 | Two CTAs, one per audience. **Recruiters:** "Download résumé (PDF)", "Email / LinkedIn", and a 30-second summary card. **Technical:** "View the code on GitHub", "Architecture doc / runbook / data dictionary", "Raw metrics (`metrics.md`)". | S | Q5, Q7 |
| 2.9 | Sharing: page title, meta description, an Open Graph image (static card with the headline stat). | S | 2.3 |

### Low

| # | Task | Effort | Depends on |
|---|---|---|---|
| 2.10 | "Try a shot": click the rink and see the xG for that spot (from a precomputed grid, so no model serving). | L | 2.7c |
| 2.11 | Downloadable model card (intended use, data, metrics, limits). | S | 2.6 |

---

## Part 3: Team logos

### High

| # | Task | Effort | Depends on |
|---|---|---|---|
| 3.1 | **Licensing decision (blocks the rest).** NHL and club logos are registered trademarks of the NHL and its teams. There's no public license, and `assets.nhle.com` is an undocumented CDN. Showing logos to *identify* teams on a non-commercial site is common practice, but it isn't permission. Options: **(a)** hotlink the NHL CDN with a footer disclaimer; **(b)** self-host copies (redistribution, so riskier); **(c)** abbreviation badges in team colors (no risk). Recommendation: (a) with (c) as the automatic fallback, plus *"NHL and team marks are trademarks of the NHL and its teams. YunoPuck is not affiliated with or endorsed by the NHL."* This isn't legal advice. Since the site is part of an application to an NHL club, decide this deliberately. | S | Q3 |
| 3.2 | Key logos by **abbreviation**, not name: replace `getTeamEmoji(name)` with `teamLogo(abbrev)` using the `home_abbrev`/`away_abbrev` the API already returns. Prefer the logo URL from the NHL payload (schedule `homeTeam.logo`/`darkLogo`; standings `teamLogo`, which carries `?season=` for historical marks); otherwise `https://assets.nhle.com/logos/nhl/svg/{ABBR}_dark.svg` on dark backgrounds and `_light.svg` on light ones. | S | 3.1 |
| 3.3 | Logo component: `<img>` in a fixed square box, `object-fit: contain`, explicit `width`/`height` (no layout shift), `loading="lazy"`, `decoding="async"`. Sizes: **24 px** inline (lists, probability labels), **48 px** game cards, **96 px** detail/hero. Vertically centred with the team name. Wide marks (VGK, TBL) get ~8 % padding so all 32 look the same size. `alt=""` when the team name is right next to it, otherwise "New Jersey Devils logo". | S | 1.2 |
| 3.4 | Fallback: on load error, or for a team with no logo (historical ARI, ATL…), show a 3-letter badge in the team's primary color, with a text contrast check. Test by blocking the CDN. | S | 3.3 |

### Medium

| # | Task | Effort | Depends on |
|---|---|---|---|
| 3.5 | Remove every emoji placeholder: delete the `teamEmojis` map (66 entries) and the 6 call sites in `nhl_html.py`; add a test that no team emoji remains in the templates. | S | 3.2, 3.3 |
| 3.6 | Historical correctness: past-season views ask for that season's logo (`?season=`), so the Coyotes stay the Coyotes in 2023-24. | S | 3.2 |
| 3.7 | Delivery: `<link rel="preconnect" href="https://assets.nhle.com">`; add `img-src assets.nhle.com` if a Content-Security-Policy is added; logos are SVG, so one file covers every size. | S | 3.2 |

### Low

| # | Task | Effort | Depends on |
|---|---|---|---|
| 3.8 | Self-hosted logo cache, only if 3.1 allows it and the CDN proves unreliable. | M | 3.1 |

---

## Suggested order

1. Answer the open questions (below).
2. 1.1 templates → 1.2 tokens → 1.3 type → 3.1–3.4 logos → 1.4 components → 1.5, 1.6 (the site now looks and works like the new design).
3. 2.1 data → 2.2–2.5 (an honest model page) → 2.6–2.8.
4. Medium items, then Low.
5. Deploy (T0.9), or recruiters won't see it.

Minimum slice for a first public version: 1.1–1.6, 3.1–3.5, 2.1–2.5 and 2.8. About 6–8 working days.

## Open questions

1. **Brand direction:** league-neutral (the palette above), or Devils-leaning red and black for the application? The site shows all 32 teams either way.
2. **Identity:** is there a YunoPuck logo or wordmark, or should one be designed (a simple SVG wordmark in the display font is S)?
3. **Logos:** are you comfortable hotlinking the NHL's CDN with a disclaimer, or should it be abbreviation badges until you've asked? (3.1)
4. **Headline numbers:** xG improvement, pipeline scale, and the live forward-test record? Should the win model's accuracy appear in the hero, or only in the deep dive with its baselines?
5. **Audience balance:** how deep should the technical section go, and should it be open or collapsed by default?
6. **Data for the page:** OK for the export step to write a JSON summary now, before T4.5's Postgres tables exist?
7. **Recruiter CTA:** should a résumé PDF be public on the site? (The résumés in `private/` are never committed, so a public copy would be a deliberate step.) Email, LinkedIn, or both?
8. **Scope:** only `/`, `/analytics` and the new `/model`? Do login/register screens need restyling? Should `/live-scores-test` stay public?
9. **Timing:** is any of this meant for the application due Friday 2026-12-04, or for after? With no live deployment yet, a recruiter can't see it before T0.9.
10. **Stack:** OK to stay server-rendered with Jinja2 templates, or do you want React/Vite?

## Decisions (2026-12-03)

| # | Question | Decision |
|---|---|---|
| Q9 | Timing | Minimal slice by Friday 2026-12-04 (still not public until T0.9 deploys it). |
| Q1 | Brand | Neutral hockey default; the visitor picks the team they support and the whole UI re-themes to that team's colors (contrast-checked). 1.12 moves to High. |
| Q3 | Logos | NHL CDN SVGs + "not affiliated" disclaimer; abbreviation badges as automatic fallback. |
| Q10 | Stack | Jinja2 templates + static CSS; no SPA. |
| Q4 | Hero | Scale (games, shots), xG vs baseline, live forward-test record, and win accuracy shown with its baseline beside it. |
| Q5 | Depth | Full technical deep dive, collapsed by default. |
| Q6 | Data | Export step writes a model summary JSON now; swap to a served table in T4.5. |
| Q7 | Recruiter CTA | GitHub and LinkedIn links (no public résumé, no email). |
| Q2 | Identity | Design a simple SVG wordmark that takes the chosen team's colors. |
| Q8 | Scope | Claude's pick: `/` and new `/model` in the slice; `/analytics` gets the shared base styles; `/live-scores-test` off the public site. |
| — | Team pick storage | Browser only (localStorage), no account needed. |

## Status after the Friday slice (2026-12-03)

**Done:**
- 1.1 Jinja2 templates and static CSS/JS. `nhl_html.py` and `analytics_html.py` are removed (git history keeps them).
- 1.2 tokens. 1.4 components. 1.5 copy and state fixes ("Model prediction"; a missing prediction shows a neutral notice).
- 1.6 accessibility: contrast checked for all 32 team themes in tests; reduced motion; focus ring; the dialog takes focus, closes on Escape and returns focus.
- 1.7 rink-lines SVG. 1.11 Chart.js 4.4.1 pinned, with dark theme and team colors. 1.12 per-team theming through the team picker.
- 2.1 as a JSON summary (`src/yunopuck/site_summary.py`, DAG task `export_model_summary`). No `/api/model/summary` endpoint yet; the page renders the summary server-side.
- 2.2–2.6. 2.7 (b) and (f): xG and win calibration charts, plus the latest locked predictions. 2.8 with GitHub and LinkedIn only (Q7).
- 3.1 (a) with (c). 3.2 keyed by abbreviation. 3.3 sizes 24/48/96. 3.4 badge fallback, checked in the browser with an unknown team code. 3.5 emoji removed, with a test. 3.7 preconnect.
- Wordmark (Q2).

**Partly done:**
- 1.3: fonts load from Google Fonts. Self-hosting needs an OK to download the font files.
- 1.8: emoji are gone, but there's no icon sprite yet.

**Not started:** 1.9 hover and goal-pulse motion polish; 1.10 grid breakpoints beyond the current ones; 1.13; 1.14; 2.7 (a), (c), (d), (e); 2.9; 2.10; 2.11; 3.6; 3.8.

**Known gaps:**
- The Docker image leaves out `warehouse/`, so production `/model` says the numbers "aren't published yet" until the summary is wired into the deploy (T4.5 / T0.9).
- Nothing is public until T0.9.
