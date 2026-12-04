/* YunoPuck "How it works" page: calibration charts from the pipeline's model summary (embedded as JSON). */
(function () {
  "use strict";
  function draw() {
    var el = document.getElementById("modelData");
    if (!el || !window.Chart) return;
    var data = JSON.parse(el.textContent);
    var css = getComputedStyle(document.documentElement);
    var token = function (n, f) { return (css.getPropertyValue(n) || f).trim(); };
    var accent = token("--accent-bar", "#E4002B"), muted = token("--muted", "#9AA8BA");
    var grid = "rgba(244, 247, 250, 0.08)";
    Chart.defaults.color = muted;
    Chart.defaults.borderColor = grid;
    Chart.defaults.font.family = token("--font-body", "system-ui");
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function calibration(id, bins, max, label) {
      var canvas = document.getElementById(id);
      if (!canvas || !bins.length) return;
      var existing = Chart.getChart(canvas);
      if (existing) existing.destroy();
      var pct = function (v) { return (v * 100).toFixed(max < 0.5 ? 1 : 0) + "%"; };
      new Chart(canvas, {
        type: "scatter",
        data: { datasets: [
          { label: label, data: bins.map(function (b) { return { x: b.predicted, y: b.observed, n: b.n }; }),
            backgroundColor: accent, borderColor: accent, pointRadius: 6, pointHoverRadius: 8, pointHitRadius: 12 },
          { label: "Perfect calibration", type: "line", data: [{ x: 0, y: 0 }, { x: max, y: max }],
            borderColor: muted, borderDash: [6, 6], borderWidth: 1, pointRadius: 0 }
        ] },
        options: {
          responsive: true, maintainAspectRatio: false, animation: reduce ? false : { duration: 500 },
          plugins: { legend: { position: "bottom" },
            tooltip: { callbacks: { label: function (c) {
              return c.raw.n ? "predicted " + pct(c.raw.x) + ", actual " + pct(c.raw.y) + " (" + c.raw.n.toLocaleString() + ")" : "";
            } } } },
          scales: {
            x: { min: 0, max: max, title: { display: true, text: "Predicted" }, ticks: { callback: pct } },
            y: { min: 0, max: max, title: { display: true, text: "Actual" }, ticks: { callback: pct } }
          }
        }
      });
    }
    var xgMax = Math.min(1, Math.ceil(Math.max.apply(null, data.xg.map(function (b) { return Math.max(b.predicted, b.observed); }).concat([0.1])) * 10) / 10);
    calibration("xgCalibration", data.xg, xgMax, "Shot bins");
    calibration("winCalibration", data.win, 1, "Game bins");
  }
  document.addEventListener("DOMContentLoaded", draw);
  document.addEventListener("yunopuck:team", function () { setTimeout(draw, 0); });   // recolor for the new team
})();
