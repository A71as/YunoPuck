/* YunoPuck Record page: month, calibration and team charts from the record the server embeds (#recordData).
   Every chart also has a "Show the numbers" table in the page, so nothing here is the only copy of a number. */
(function () {
  "use strict";
  function draw() {
    var el = document.getElementById("recordData");
    if (!el || !window.Chart) return;
    var data = JSON.parse(el.textContent);
    var css = getComputedStyle(document.documentElement);
    var token = function (n, f) { return (css.getPropertyValue(n) || f).trim(); };
    var accent = token("--accent-bar", "#E4002B"), muted = token("--muted", "#9AA8BA"), ice = token("--ice", "#F4F7FA");
    Chart.defaults.color = muted;
    Chart.defaults.borderColor = "rgba(244, 247, 250, 0.08)";
    Chart.defaults.font.family = token("--font-body", "system-ui");
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var pct = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
    var monthName = function (m) {
      return new Date(m + "-15T12:00:00").toLocaleDateString(undefined, { month: "short", year: "2-digit" });
    };
    var base = {
      responsive: true, maintainAspectRatio: false, animation: reduce ? false : { duration: 400 },
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { display: false } }
    };

    function chart(id, config) {
      var canvas = document.getElementById(id);
      if (!canvas) return;
      var old = Chart.getChart(canvas);
      if (old) old.destroy();
      new Chart(canvas, config);
    }

    var months = data.months.filter(function (m) { return !m.small; });   // under 30 games: table only
    chart("monthChart", {
      type: "bar",
      data: { labels: months.map(function (m) { return monthName(m.month); }),
        datasets: [{ label: "Called right", data: months.map(function (m) { return m.accuracy; }),
          backgroundColor: accent, borderRadius: 4, borderSkipped: "start", games: months.map(function (m) { return m.games; }) }] },
      options: Object.assign({}, base, {
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) {
          return pct.format(c.raw) + " of " + c.dataset.games[c.dataIndex].toLocaleString() + " games";
        } } } },
        scales: { y: { min: 0, max: 1, ticks: { callback: function (v) { return pct.format(v); } } } }
      })
    });

    chart("calibrationChart", {
      type: "bar",
      data: { labels: data.calibration.map(function (b) { return b.label; }),
        datasets: [
          { label: "Pick won", data: data.calibration.map(function (b) { return b.observed; }),
            backgroundColor: accent, borderRadius: 4, borderSkipped: "start", order: 2 },
          { label: "Model said", type: "line", data: data.calibration.map(function (b) { return b.predicted; }),
            borderColor: ice, backgroundColor: ice, borderWidth: 2, pointRadius: 5, pointHitRadius: 12, tension: 0, order: 1 }
        ] },
      options: Object.assign({}, base, {
        plugins: { legend: { display: true, position: "bottom" }, tooltip: { callbacks: { label: function (c) {
          return c.dataset.label + ": " + pct.format(c.raw);
        } } } },
        scales: { y: { min: 0, max: 1, ticks: { callback: function (v) { return pct.format(v); } } } }
      })
    });

    if (data.teams.length) {
      chart("teamChart", {
        type: "bar",
        data: { labels: data.teams.map(function (t) { return t.team; }),
          datasets: [{ label: "Called right", data: data.teams.map(function (t) { return t.accuracy; }),
            backgroundColor: accent, borderRadius: 4, borderSkipped: "start" }] },
        options: Object.assign({}, base, {
          indexAxis: "y",
          interaction: { mode: "index", intersect: false, axis: "y" },
          plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) {
            return pct.format(c.raw) + " of " + data.teams[c.dataIndex].games.toLocaleString() + " games";
          } } } },
          scales: { x: { min: 0, max: 1, ticks: { callback: function (v) { return pct.format(v); } } } }
        })
      });
    }
  }
  document.addEventListener("DOMContentLoaded", draw);
  document.addEventListener("yunopuck:team", function () { setTimeout(draw, 0); });   // recolor for the new team
})();
