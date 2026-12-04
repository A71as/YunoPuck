/* YunoPuck Tonight page: the day's games with each pick on its card (D27). The record above them is rendered by the
   server. Logos, escaping and team themes come from site.js (window.YunoPuck). */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) { return window.YunoPuck.escapeHtml(s); };
  var games = [];

  function formatGameTime(t) {
    if (!t || t === "TBD") return "Time TBD";
    var d = new Date(t);
    return isNaN(d) ? t : d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" });
  }

  function localDate(d) {
    var m = String(d.getMonth() + 1).padStart(2, "0"), day = String(d.getDate()).padStart(2, "0");
    return d.getFullYear() + "-" + m + "-" + day;
  }

  function initDatePicker() {
    /* the calendar runs from the first day with any pick to the last day the pipeline predicts ahead */
    var cfg = window.YUNOPUCK || {};
    var input = $("gameDate"), today = new Date(), max = new Date();
    max.setDate(today.getDate() + (Number(cfg.ahead_days) || 7));
    input.value = localDate(today);
    if (cfg.first_pick_date) input.min = cfg.first_pick_date;
    input.max = localDate(max);
  }

  function teamBlock(abbrev, name, side) {
    return '<div class="team">' + window.YunoPuck.teamLogo(abbrev, 48, true) +
      '<div class="team-name">' + esc(name) + '</div><div class="team-badge">' + side + "</div></div>";
  }

  function statePill(game) {
    if (game.game_state === "LIVE" || game.game_state === "CRIT") return '<span class="pill pill-live">Live</span>';
    if (game.game_state === "FINAL" || game.game_state === "OFF") {
      return '<span class="pill">Final ' + esc(game.away_score) + "–" + esc(game.home_score) + "</span>";
    }
    return '<span class="pill">' + esc(formatGameTime(game.time)) + "</span>";
  }

  /* match by NHL game id, else by the two team codes */
  function findPick(picks, g) {
    var id = Number(g.event_id);
    return picks.filter(function (p) { return id && p.game_id === id; })[0] ||
      picks.filter(function (p) { return p.home_abbrev === g.home_abbrev && p.away_abbrev === g.away_abbrev; })[0] || null;
  }

  function pickBlock(i, g, p, date) {
    if (!p) {
      var notStarted = !g.game_state || g.game_state === "FUT" || g.game_state === "PRE";
      var future = notStarted && date >= localDate(new Date());
      return '<p class="pick-missing">' + (future
        ? "The pick posts at noon ET, before puck drop."
        : "No pick was made for this game.") + "</p>";
    }
    var home = Math.max(0, Math.min(100, Math.round(Number(p.home_prob) || 50))), away = 100 - home;
    var homePicked = home >= away;
    var themes = window.YunoPuck.themes;
    var awayColor = (themes[g.away_abbrev] || {}).bar || "#9AA8BA";
    var homeColor = (themes[g.home_abbrev] || {}).bar || "#F4F7FA";
    var result = "";
    if (p.provisional) {
      var tip = (window.YUNOPUCK || {}).early_pick_tip ||
        "Made days ahead from today’s data; updated each morning and final at noon ET on game day.";
      result = '<span class="pill" title="' + esc(tip) + '">Early pick</span>';
    } else if (p.result) {
      result = '<span class="pill ' + (p.result.correct ? "pill-win" : "pill-loss") + '">' +
        (p.result.correct ? "Called it" : "Missed") + "</span>";
    } else if (p.is_locked) {
      result = '<span class="pill">Locked at puck drop</span>';
    }
    return '<div class="prediction">' +
      '<p class="pick-line"><span class="pick-label">Pick</span> <strong>' + esc(homePicked ? g.home_team : g.away_team) +
      "</strong> " + (homePicked ? home : away) + "%</p>" +
      '<div class="prob-labels"><span>' + esc(g.away_abbrev) + " " + away + "%</span><span>" + home + "% " +
      esc(g.home_abbrev) + "</span></div>" +
      '<div class="prob-bar" role="img" aria-label="' + esc(g.away_team) + " " + away + " percent, " + esc(g.home_team) +
      " " + home + ' percent"><span style="background:' + awayColor + '" data-w="' + away + '"></span><span style="background:' +
      homeColor + '" data-w="' + home + '"></span></div>' +
      (result ? '<div class="meta-row">' + result + "</div>" : "") +
      (p.analysis ? '<button class="btn btn-secondary btn-block" type="button" data-why="' + i + '">Why this pick</button>' : "") +
      "</div>";
  }

  /* ---- team view: today's game (top), then the schedule, then season analytics (bottom) -------------------- */
  var dash = "—";
  var dayState = { date: null, games: null };      /* what loadGames last fetched; games = null while loading/failed */
  var statusToken = 0, seasonToken = 0, seasonCache = {};

  function currentTeam() {
    var t = document.documentElement.dataset.team;
    return t && window.YunoPuck.teams[t] ? t : null;
  }
  function num(v, digits) { return v == null || isNaN(v) ? dash : Number(v).toFixed(digits); }
  function signed(v, digits) { return v == null || isNaN(v) ? dash : (v > 0 ? "+" : "") + Number(v).toFixed(digits); }
  function pct(v) { return v == null || isNaN(v) ? dash : (Number(v) * 100).toFixed(1) + "%"; }
  function sv(v) { return v == null || isNaN(v) ? dash : Number(v).toFixed(3).replace(/^0/, ""); }
  function whole(v) { return v == null || isNaN(v) ? dash : String(Math.round(v)); }
  function mug(url, name) {
    return url ? '<img class="team-mug" src="' + esc(url) + '" alt="Headshot of ' + esc(name) +
      '" width="40" height="40" loading="lazy" decoding="async">' : '<span class="team-mug team-mug-empty" aria-hidden="true"></span>';
  }
  function setStatus(date, html) {
    var today = date === localDate(new Date());
    $("teamStatusTitle").textContent = today ? "Today’s Game" : "Game on " + date;
    $("teamStatusBody").innerHTML = html;
  }

  function gameSummary(g, team) {
    var home = g.home_abbrev === team, opp = home ? g.away_abbrev : g.home_abbrev;
    var oppName = home ? g.away_team : g.home_team;
    var line = '<div class="team-game-matchup">' + window.YunoPuck.teamLogo(opp, 48, true) +
      "<div><p class=\"team-game-title\">" + (home ? "vs " : "at ") + esc(oppName) + "</p>" +
      '<p class="team-game-meta">' + (home ? "Home" : "Away") + (g.venue ? " · " + esc(g.venue) : "") + "</p></div></div>";
    var state = "";
    if (g.game_state === "LIVE" || g.game_state === "CRIT") state = '<span class="pill pill-live">Live</span> ';
    else if (g.game_state === "FINAL" || g.game_state === "OFF") state = '<span class="pill">Final</span> ';
    else state = '<span class="pill">' + esc(formatGameTime(g.time)) + "</span>";
    var started = g.game_state && g.game_state !== "FUT" && g.game_state !== "PRE";
    var score = started && g.home_score != null && g.away_score != null
      ? '<p class="team-game-score">' + esc(g.away_abbrev) + " " + esc(g.away_score) + ", " + esc(g.home_abbrev) + " " +
        esc(g.home_score) + "</p>" : "";
    return line + '<div class="meta-row">' + state + "</div>" + score;
  }

  function noGameHtml(name, date) {
    var today = date === localDate(new Date());
    return "<p class=\"team-game-title\">" +
      esc(today ? "No " + name + " game today." : "No " + name + " game on " + date + ".") + "</p>";
  }

  function nextGameHtml(ng) {
    if (!ng) return '<p class="team-next">No further games are scheduled this season.</p>';
    var meta = (ng.home_away === "home" ? "Home" : "Away") + (ng.venue ? " · " + ng.venue : "") +
      (ng.start_time_utc ? " · " + formatGameTime(ng.start_time_utc) : "");
    return '<p class="team-next">Next game: ' + esc(ng.opponent_name) + " on " + esc(ng.date) + ".</p>" +
      '<p class="team-game-meta">' + esc(meta) + "</p>";
  }

  /* Section 1. Uses the games already fetched for the picked date; asks the server for the next game only when the
     team is off that day. A newer call (team or date changed) makes an older answer stale. */
  async function renderTeamStatus() {
    var team = currentTeam(), box = $("teamStatus");
    var token = ++statusToken;
    if (!team) { box.hidden = true; return; }
    box.hidden = false;
    var date = dayState.date || $("gameDate").value || localDate(new Date());
    var name = window.YunoPuck.teams[team];
    if (dayState.games === null) {
      setStatus(date, '<p class="team-game-meta">' + (dayState.failed ? "Couldn’t load the schedule for this date. Try Refresh."
        : "Loading…") + "</p>");
      return;
    }
    var g = dayState.games.filter(function (x) { return x.home_abbrev === team || x.away_abbrev === team; })[0];
    if (g) { setStatus(date, gameSummary(g, team)); return; }
    setStatus(date, noGameHtml(name, date) + '<p class="team-game-meta">Looking up the next game…</p>');
    try {
      var r = await fetch("/api/teams/" + encodeURIComponent(team) + "/next-game?after=" + encodeURIComponent(date));
      var data = await r.json();
      if (token !== statusToken) return;
      if (!r.ok) throw new Error(data.detail || "HTTP " + r.status);
      setStatus(date, noGameHtml(name, date) + nextGameHtml(data.next_game));
    } catch (e) {
      if (token !== statusToken) return;
      setStatus(date, noGameHtml(name, date) + '<p class="team-game-meta">Couldn’t look up the next game. ' +
        esc(e.message) + "</p>");
    }
  }

  function playersTable(d) {
    if (!d.skaters.length) return '<div class="notice">No skater stats for this team yet.</div>';
    var rows = d.skaters.map(function (p) {
      return '<tr><th scope="row"><span class="team-who">' + mug(p.headshot_url, p.name) + "<span>" + esc(p.name) +
        "</span></span></th><td>" + esc(p.position || dash) + '</td><td class="right">' + whole(p.games_played) +
        '</td><td class="right">' + signed(p.xg_diff_per60, 2) + '</td><td class="right">' + num(p.game_score, 1) +
        '</td><td class="right">' + num(p.game_score_per_game, 2) + "</td></tr>";
    }).join("");
    return '<div class="table-scroll"><table class="data-table team-table"><caption class="team-sr">Top skaters by Game Score, ' +
      'with on-ice xG +/- per 60</caption><thead><tr><th scope="col">Player</th><th scope="col">Pos</th>' +
      '<th scope="col" class="right">GP</th><th scope="col" class="right">On-ice xG +/- per 60</th>' +
      '<th scope="col" class="right">Game Score (MoneyPuck)</th><th scope="col" class="right">Game Score per game</th></tr></thead><tbody>' +
      rows + "</tbody></table></div>";
  }

  function goaliesTable(d) {
    if (!d.goalies.length) return '<div class="notice">No goalie stats for this team yet.</div>';
    var rows = d.goalies.map(function (g) {
      return '<tr><th scope="row"><span class="team-who">' + mug(g.headshot_url, g.name) + "<span>" + esc(g.name) +
        '</span></span></th><td class="right">' + whole(g.games_played) + '</td><td class="right">' + sv(g.save_pct) +
        '</td><td class="right">' + signed(g.gsax, 1) + '</td><td class="right">' + signed(g.gsax_per60, 2) + "</td></tr>";
    }).join("");
    return '<div class="table-scroll"><table class="data-table team-table"><caption class="team-sr">Goalies: games, save ' +
      'percentage and goals saved above expected</caption><thead><tr><th scope="col">Goalie</th>' +
      '<th scope="col" class="right">GP</th><th scope="col" class="right">SV%</th>' +
      '<th scope="col" class="right">GSAx</th><th scope="col" class="right">GSAx per 60</th></tr></thead><tbody>' +
      rows + "</tbody></table></div>";
  }

  function teamStatsTable(d) {
    var s = d.stats;
    if (!s) return '<div class="notice">Team stats aren’t available yet. They load with the next daily update.</div>';
    var record = s.wins == null ? dash : s.wins + "-" + s.losses + "-" + s.ot_losses + (s.points == null ? "" : " (" + s.points + " pts)");
    var rows = [
      ["Record (W-L-OTL)", record, "NHL"],
      ["Goals for", whole(s.goals_for) + " (" + num(s.goals_for_per_game, 2) + " per game)", "NHL"],
      ["Goals against", whole(s.goals_against) + " (" + num(s.goals_against_per_game, 2) + " per game)", "NHL"],
      ["xGF% (5-on-5)", pct(s.xgf_pct_5v5), "MoneyPuck"],
      ["CF% (5-on-5)", pct(s.cf_pct_5v5), "MoneyPuck"],
      ["Power play %", pct(s.power_play_pct), "NHL"],
      ["Penalty kill %", pct(s.penalty_kill_pct), "NHL"]
    ].map(function (r) {
      return '<tr><th scope="row">' + esc(r[0]) + '</th><td class="right">' + esc(r[1]) + "</td><td>" + esc(r[2]) + "</td></tr>";
    }).join("");
    return '<div class="table-scroll"><table class="data-table team-table"><caption class="team-sr">Team stats with their ' +
      'data source</caption><thead><tr><th scope="col">Stat</th><th scope="col" class="right">Value</th>' +
      '<th scope="col">Source</th></tr></thead><tbody>' + rows + "</tbody></table></div>";
  }

  function analyticsHtml(d) {
    return '<div class="team-blocks">' +
      '<div class="chart-card"><h3>Most Impactful Players</h3><p>Top ' + d.skaters.length + " skaters by Game Score, at least " +
      d.min_games + " games played. <strong>On-ice xG +/- per 60:</strong> expected goals for minus against while the " +
      "player is on the ice, per 60 minutes. <strong>Game Score (MoneyPuck):</strong> one number per game that weighs " +
      "goals, assists, shots, penalties and on-ice results, shown as the season total and per game.</p>" +
      playersTable(d) + "</div>" +
      '<div class="chart-card"><h3>Goaltending</h3><p>SV% is save percentage. GSAx is goals saved above expected: ' +
      "expected goals on the shots faced minus goals allowed. MoneyPuck lists games played, not starts.</p>" +
      goaliesTable(d) + "</div>" +
      '<div class="chart-card"><h3>Team Stats</h3><p>Record, goals and special teams from the NHL; xGF% and CF% ' +
      "(five-on-five shares of expected goals and shot attempts) from MoneyPuck.</p>" + teamStatsTable(d) + "</div></div>";
  }

  /* Section 3. Fetched once per team, then kept for the visit. */
  async function renderTeamAnalytics() {
    var team = currentTeam(), box = $("teamAnalytics");
    var token = ++seasonToken;
    if (!team) { box.hidden = true; return; }
    box.hidden = false;
    var name = window.YunoPuck.teams[team];
    $("teamAnalyticsTitle").textContent = "Season Analytics";
    $("teamAnalyticsLede").textContent = name + (seasonCache[team] && seasonCache[team].season
      ? ", " + String(seasonCache[team].season).slice(0, 4) + "–" + String(seasonCache[team].season).slice(6, 8) : "") +
      ". Player data: MoneyPuck and the NHL.";
    if (seasonCache[team]) { $("teamAnalyticsBody").innerHTML = analyticsHtml(seasonCache[team]); return; }
    $("teamAnalyticsBody").innerHTML = '<p class="team-game-meta">Loading season analytics…</p>';
    try {
      var r = await fetch("/api/teams/" + encodeURIComponent(team) + "/season");
      var data = await r.json();
      if (!r.ok) throw new Error(data.detail || "HTTP " + r.status);
      seasonCache[team] = data;
      if (token !== seasonToken) return;
      renderTeamAnalytics();
    } catch (e) {
      if (token !== seasonToken) return;
      $("teamAnalyticsBody").innerHTML = '<div class="notice notice-error"><strong>Couldn’t load season analytics.</strong> ' +
        esc(e.message) + " Check your connection and try again.</div>";
    }
  }

  function renderTeamView() { renderTeamStatus(); renderTeamAnalytics(); }

  async function loadGames() {
    var date = $("gameDate").value || localDate(new Date());
    dayState = { date: date, games: null, failed: false };
    renderTeamStatus();
    $("loading").style.display = "block";
    try {
      var results = await Promise.all([
        fetch("/api/games/" + encodeURIComponent(date)).then(function (r) { return r.json(); }),
        fetch("/api/picks/" + encodeURIComponent(date)).then(function (r) { return r.ok ? r.json() : { picks: [] }; })
          .catch(function () { return { picks: [] }; })
      ]);
      var data = results[0], picks = results[1].picks || [];
      $("loading").style.display = "none";
      var label = new Date(date + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
      games = (data.success && data.games) || [];
      if (dayState.date === date) {
        if (data.success) dayState.games = games; else dayState.failed = true;
        renderTeamStatus();
      }
      if (!games.length) {
        $("dateHeader").textContent = label;
        $("gamesGrid").innerHTML = '<div class="no-games"><h3>No games on ' + esc(label) +
          "</h3><p>Pick another date.</p></div>";
        return;
      }
      $("dateHeader").textContent = label + " · " + games.length + " games";
      $("gamesGrid").innerHTML = games.map(function (g, i) {
        var p = findPick(picks, g);
        g.analysis = p ? p.analysis : "";
        return '<article class="game-card" aria-label="' + esc(g.away_team) + " at " + esc(g.home_team) + '">' +
          '<div class="matchup">' + teamBlock(g.away_abbrev, g.away_team, "Away") + '<div class="vs">at</div>' +
          teamBlock(g.home_abbrev, g.home_team, "Home") + "</div>" +
          '<div class="meta-row">' + statePill(g) + "</div>" + pickBlock(i, g, p, date) + "</article>";
      }).join("");
      requestAnimationFrame(function () {
        $("gamesGrid").querySelectorAll(".prob-bar span").forEach(function (s) { s.style.width = s.dataset.w + "%"; });
      });
    } catch (e) {
      $("loading").style.display = "none";
      if (dayState.date === date) { dayState.failed = true; renderTeamStatus(); }
      $("gamesGrid").innerHTML = '<div class="no-games notice notice-error"><strong>Couldn’t load the games.</strong> ' +
        esc(e.message) + " Check your connection and try again.</div>";
    }
  }

  function formatAnalysis(text) {
    var html = "", inList = false;
    text.split(/\n/).forEach(function (raw) {
      var line = raw.trim();
      if (!line) return;
      var bold = function (s) { return esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>"); };
      var hdr = line.match(/^\*\*(.+?)\*\*:?\s*$/);
      if (hdr) { if (inList) { html += "</ul>"; inList = false; } html += "<h4>" + esc(hdr[1]) + "</h4>"; return; }
      var li = line.match(/^-\s+(.+)/);
      if (li) { if (!inList) { html += "<ul>"; inList = true; } html += "<li>" + bold(li[1]) + "</li>"; return; }
      if (inList) { html += "</ul>"; inList = false; }
      html += "<p>" + bold(line) + "</p>";
    });
    return html + (inList ? "</ul>" : "");
  }

  /* native <dialog>: showModal() traps focus, makes the page inert, closes on Escape; CSS locks page scroll */
  var lastFocus = null;
  function openModal(i) {
    var g = games[i];
    lastFocus = document.activeElement;
    $("modalTeams").textContent = g.away_team + " at " + g.home_team;
    $("modalAnalysisContent").innerHTML = formatAnalysis(g.analysis || "");
    $("analysisModal").showModal();
    $("modalClose").focus();
  }

  document.addEventListener("DOMContentLoaded", function () {
    initDatePicker();
    $("gameDate").addEventListener("change", loadGames);
    $("refreshBtn").addEventListener("click", loadGames);
    $("todayBtn").addEventListener("click", function () { $("gameDate").value = localDate(new Date()); loadGames(); });
    $("gamesGrid").addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (b && b.dataset.why !== undefined) openModal(Number(b.dataset.why));
    });
    var dialog = $("analysisModal");
    $("modalClose").addEventListener("click", function () { dialog.close(); });
    dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });   // backdrop
    dialog.addEventListener("close", function () { if (lastFocus) lastFocus.focus(); });
    document.addEventListener("yunopuck:team", renderTeamView);
    renderTeamAnalytics();
    loadGames();           /* also renders today's game status once the day's games are in */
  });
})();
