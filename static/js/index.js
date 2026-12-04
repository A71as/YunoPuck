/* YunoPuck predictions page. Logos, escaping and team themes come from site.js (window.YunoPuck). */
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

  var pctFormat = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });

  async function fetchAccuracy() {
    try {
      var data = await (await fetch("/api/accuracy")).json();
      if (!data.success) return;
      var a = data.overall, week = data.time_based.last_7_days;   // shape of GET /api/accuracy
      $("accuracyPercentage").textContent = a.total_predictions ? pctFormat.format(a.accuracy_percentage / 100) : "–";
      $("correctPredictions").textContent = a.correct_predictions;
      $("totalPredictions").textContent = a.total_predictions;
      $("recentPredictions").textContent = week.total;
    } catch (e) { console.error("accuracy", e); }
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

  async function loadGames() {
    var date = $("gameDate").value || localDate(new Date());
    $("loading").style.display = "block";
    try {
      var res = await fetch("/api/games/" + encodeURIComponent(date));
      var data = await res.json();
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
        return '<article class="game-card" id="game-' + i + '" aria-label="' + esc(g.away_team) + " at " + esc(g.home_team) + '">' +
          '<div class="matchup">' + teamBlock(g.away_abbrev, g.away_team, "Away") + '<div class="vs">AT</div>' +
          teamBlock(g.home_abbrev, g.home_team, "Home") + "</div>" +
          '<div class="meta-row">' + statePill(g) + "</div>" +
          '<button class="btn btn-secondary btn-block" type="button" data-game="' + i + '" id="btn-' + i + '">Model prediction</button>' +
          '<div id="prediction-' + i + '" aria-live="polite"></div></article>';
      }).join("");
    } catch (e) {
      $("loading").style.display = "none";
      $("gamesGrid").innerHTML = '<div class="no-games notice notice-error"><strong>Couldn\'t load games.</strong> ' +
        esc(e.message) + "</div>";
    }
  }

  async function analyzeGame(i) {
    var g = games[i], btn = $("btn-" + i), out = $("prediction-" + i);
    btn.disabled = true;
    btn.textContent = "Loading…";
    try {
      var res = await fetch("/api/analyze", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ home_team: g.home_team, away_team: g.away_team, game_id: Number(g.event_id) || 0,
                               game_date: $("gameDate").value })
      });
      var data = await res.json().catch(function () { return {}; });
      if (res.status === 404) {
        out.innerHTML = '<div class="notice"><strong>Prediction not posted yet.</strong> The model predicts each ' +
          "day’s games at noon ET, before puck drop, and updates a pick if tonight’s roster changes it.</div>";
      } else if (res.status === 423) {
        out.innerHTML = '<div class="notice"><strong>Locked.</strong> This game has started, so its prediction ' +
          "can no longer change.</div>";
      } else if (!res.ok) {
        throw new Error(data.detail || "The prediction service returned " + res.status);
      } else {
        showPrediction(i, data);
        fetchAccuracy();
      }
    } catch (e) {
      out.innerHTML = '<div class="notice notice-error"><strong>Couldn’t load this pick.</strong> ' + esc(e.message) +
        " Check your connection and try again.</div>";
    } finally {
      btn.disabled = false;
      btn.textContent = "Refresh prediction";
    }
  }

  function showPrediction(i, data) {
    var g = games[i];
    var home = Math.max(0, Math.min(100, Math.round(Number(data.home_prob) || 50)));
    var away = 100 - home;
    var themes = window.YunoPuck.themes;
    var awayColor = (themes[g.away_abbrev] || {}).bar || "#9AA8BA";
    var homeColor = (themes[g.home_abbrev] || {}).bar || "#F4F7FA";
    var live = "";
    if (data.game_status && data.live_home_score != null && data.live_away_score != null) {
      live = '<div class="live-score"><span>' + esc(data.live_away_score) + "</span><span aria-hidden=\"true\">–</span><span>" +
        esc(data.live_home_score) + "</span></div>";
    }
    $("prediction-" + i).innerHTML =
      '<div class="prediction">' + live +
      '<div class="prob-labels">' +
      '<div class="' + (away > home ? "favored" : "") + '"><strong>' + away + "%</strong>" + esc(g.away_abbrev) + "</div>" +
      '<div class="' + (home > away ? "favored" : "") + '" style="text-align:right"><strong>' + home + "%</strong>" + esc(g.home_abbrev) + "</div>" +
      "</div>" +
      '<div class="prob-bar" role="img" aria-label="' + esc(g.away_team) + " " + away + " percent, " + esc(g.home_team) + " " + home + ' percent">' +
      '<span style="background:' + awayColor + '" data-w="' + away + '"></span><span style="background:' + homeColor + '" data-w="' + home + '"></span></div>' +
      '<div class="meta-row"><span class="pill">Confidence ' + esc(data.confidence) + "/10</span>" +
      (data.is_locked ? '<span class="pill">Locked</span>' : "") + "</div>" +
      '<button class="btn btn-secondary btn-block" type="button" data-why="' + i + '">Why this pick</button>' +
      "</div>";
    requestAnimationFrame(function () {
      $("prediction-" + i).querySelectorAll(".prob-bar span").forEach(function (s) { s.style.width = s.dataset.w + "%"; });
    });
    games[i].analysis = data.analysis_text || data.analysis || "";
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
      if (!b) return;
      if (b.dataset.game !== undefined) analyzeGame(Number(b.dataset.game));
      if (b.dataset.why !== undefined) openModal(Number(b.dataset.why));
    });
    var dialog = $("analysisModal");
    $("modalClose").addEventListener("click", function () { dialog.close(); });
    dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });   // backdrop
    dialog.addEventListener("close", function () { if (lastFocus) lastFocus.focus(); });
    fetchAccuracy();
    loadGames();
  });
})();
