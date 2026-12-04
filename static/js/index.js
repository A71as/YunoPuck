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
    var input = $("gameDate"), today = new Date(), max = new Date();
    max.setDate(today.getDate() + 7);
    input.value = localDate(today);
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
    if (p.result) {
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

  async function loadGames() {
    var date = $("gameDate").value || localDate(new Date());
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
    loadGames();
  });
})();
