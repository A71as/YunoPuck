/* YunoPuck shared browser code: team theme picker and team logos.
   window.YUNOPUCK (set by base.html) = { teams: {abbrev: name}, themes: {abbrev: {bar, accent, ink}} } */
(function () {
  "use strict";
  var cfg = window.YUNOPUCK || { teams: {}, themes: {} };
  var KEY = "yunopuck-team";

  /* ---- team theme ---------------------------------------------------- */
  function applyTeam(abbrev) {
    if (abbrev && cfg.teams[abbrev]) document.documentElement.dataset.team = abbrev;
    else delete document.documentElement.dataset.team;
    try { abbrev ? localStorage.setItem(KEY, abbrev) : localStorage.removeItem(KEY); } catch (e) {}
    syncThemeColor();
    document.dispatchEvent(new CustomEvent("yunopuck:team", { detail: abbrev || null }));
  }

  /* the browser's toolbar color (mobile) follows the team's page color */
  function syncThemeColor() {
    var meta = document.querySelector('meta[name="theme-color"]');
    var boards = getComputedStyle(document.documentElement).getPropertyValue("--boards").trim();
    if (meta && boards) meta.setAttribute("content", boards);
  }

  document.addEventListener("DOMContentLoaded", function () {
    syncThemeColor();
    var picker = document.getElementById("teamPicker");
    if (!picker) return;
    picker.value = document.documentElement.dataset.team || "";
    picker.addEventListener("change", function () { applyTeam(picker.value); });
  });

  /* ---- logos ---------------------------------------------------------- */
  var escapeHtml = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  function badgeHtml(abbrev) {
    var t = cfg.themes[abbrev] || { accent: "#1C3046", ink: "#F4F7FA" };
    return '<span class="logo-badge" style="background:' + t.accent + ";color:" + t.ink + '">' +
      escapeHtml(abbrev || "?") + "</span>";
  }

  /* An NHL logo in a fixed box; falls back to a 3-letter badge if the image can't load.
     decorative=true when the team name is printed right next to it (alt=""). */
  function teamLogo(abbrev, size, decorative) {
    size = size || 48;
    var name = cfg.teams[abbrev] || abbrev || "Unknown team";
    if (!abbrev || !/^[A-Z]{3}$/.test(abbrev)) {
      return '<span class="logo logo-' + size + '">' + badgeHtml(abbrev) + "</span>";
    }
    var alt = decorative ? "" : escapeHtml(name) + " logo";
    var px = size === 48 ? 56 : size;
    return '<span class="logo logo-' + size + '" data-abbrev="' + abbrev + '">' +
      '<img src="https://assets.nhle.com/logos/nhl/svg/' + abbrev + '_dark.svg" alt="' + alt + '" width="' + px +
      '" height="' + px + '" loading="lazy" decoding="async" onerror="YunoPuck.logoFailed(this)"></span>';
  }

  function logoFailed(img) {
    var box = img.parentNode;
    if (box) box.innerHTML = badgeHtml(box.getAttribute("data-abbrev"));
  }

  window.YunoPuck = { teamLogo: teamLogo, logoFailed: logoFailed, escapeHtml: escapeHtml, applyTeam: applyTeam,
                    themes: cfg.themes, teams: cfg.teams };
})();
