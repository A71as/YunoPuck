/* YunoPuck Record page: rolling accuracy, confidence tiers, calibration, month and team charts from the record the
   server embeds (#recordData). Every chart also has a "Show the numbers" table in the page, so nothing here is the
   only copy of a number. Two-series charts pair the accent with a dashed neutral line (colorblind-safe), never red
   against green. */
(function () {
  "use strict";
  var DAY = 86400000;

  function draw() {
    var el = document.getElementById("recordData");
    if (!el || !window.Chart) return;
    var data = JSON.parse(el.textContent);
    var css = getComputedStyle(document.documentElement);
    var token = function (n, f) { return (css.getPropertyValue(n) || f).trim(); };
    var accent = token("--accent-bar", "#E4002B"), muted = token("--muted", "#9AA8BA");
    Chart.defaults.color = muted;
    Chart.defaults.borderColor = "rgba(244, 247, 250, 0.08)";
    Chart.defaults.font.family = token("--font-body", "system-ui");
    Chart.defaults.font.size = 13;
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;   // prefers-reduced-motion
    var pctFmt = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
    var pct = function (v) { return pctFmt.format(v); };
    var num = function (v) { return v.toLocaleString(); };
    var tick = function (v) { return pctFmt.format(v); };
    var monthName = function (m) {
      return new Date(m + "-15T12:00:00").toLocaleDateString(undefined, { month: "short", year: "2-digit" });
    };
    var dayName = function (d) {
      return new Date(d + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
    };
    var axisTitle = function (text) { return { display: true, text: text, color: muted, font: { size: 13 } }; };
    var legend = { display: true, position: "bottom", labels: { font: { size: 13 }, usePointStyle: true } };
    var dashed = { borderColor: muted, backgroundColor: muted, borderDash: [6, 5], borderWidth: 2, pointRadius: 0,
      pointHitRadius: 8, tension: 0 };
    var base = {
      responsive: true, maintainAspectRatio: false, animation: reduce ? false : { duration: 400 },
      interaction: { mode: "index", intersect: false }
    };
    var tooltip = function (callbacks) {
      return { bodyFont: { size: 13 }, titleFont: { size: 13 }, callbacks: callbacks };
    };

    function chart(id, config) {
      var canvas = document.getElementById(id);
      if (!canvas) return null;
      var old = Chart.getChart(canvas);
      if (old) old.destroy();
      return new Chart(canvas, config);
    }

    // ---- Rolling accuracy, with a 7 days / 30 days / season toggle -------------------------------------------
    var roll = data.rolling && data.rolling.points;
    if (roll && roll.length) {
      var last = Date.parse(roll[roll.length - 1].date + "T12:00:00Z");
      var within = function (days) {
        if (days === "season") return roll;
        return roll.filter(function (p) { return last - Date.parse(p.date + "T12:00:00Z") < days * DAY; });
      };
      var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-range]"));
      buttons.forEach(function (b) {   // a range with fewer than two points has nothing to draw: hide it
        var key = b.getAttribute("data-range");
        b.hidden = within(key === "season" ? key : Number(key)).length < 2;
      });
      var rollChart = chart("rollingChart", {
        type: "line",
        data: { labels: [], datasets: [
          { label: "Called right (last " + data.rolling.window + " games)", data: [], borderColor: accent,
            backgroundColor: accent, borderWidth: 3, pointRadius: 0, pointHitRadius: 8, tension: 0.2 },
          Object.assign({ label: "Home team every game", data: [] }, dashed)
        ] },
        options: Object.assign({}, base, {
          plugins: { legend: legend, tooltip: tooltip({
            label: function (c) { return c.dataset.label + ": " + pct(c.raw); },
            footer: function (items) {
              var p = items.length && rollChart.$points[items[0].dataIndex];
              return p ? "Last " + num(p.n) + " games, through " + p.date : "";
            } }) },
          scales: {
            x: { title: axisTitle("Date"), ticks: { maxTicksLimit: 8, maxRotation: 0 } },
            y: { title: axisTitle("Share of games"), ticks: { callback: tick }, grace: "5%" }
          }
        })
      });
      var show = function (key) {
        var pts = within(key === "season" ? key : Number(key));
        rollChart.$points = pts;
        rollChart.data.labels = pts.map(function (p) { return dayName(p.date); });
        rollChart.data.datasets[0].data = pts.map(function (p) { return p.accuracy; });
        rollChart.data.datasets[1].data = pts.map(function (p) { return p.home_rate; });
        rollChart.update();
        buttons.forEach(function (b) {
          b.setAttribute("aria-pressed", String(b.getAttribute("data-range") === String(key)));
        });
      };
      buttons.forEach(function (b) {
        b.onclick = function () { show(b.getAttribute("data-range")); };   // assigned, so a redraw never stacks handlers
      });
      var pressed = document.querySelector('[data-range][aria-pressed="true"]');
      show(pressed ? pressed.getAttribute("data-range") : "season");
    }

    // ---- Confidence tiers: accuracy per band, game count under each bar ----------------------------------------
    var tiers = data.calibration;
    chart("tierChart", {
      type: "bar",
      data: { labels: tiers.map(function (b) { return [b.label, num(b.n) + (b.n === 1 ? " game" : " games")]; }),
        datasets: [{ label: "Pick won", data: tiers.map(function (b) { return b.observed; }), backgroundColor: accent,
          borderRadius: 4, borderSkipped: "start" }] },
      options: Object.assign({}, base, {
        plugins: { legend: { display: false }, tooltip: tooltip({
          title: function (items) { return "Win chance " + tiers[items[0].dataIndex].label; },
          label: function (c) {
            var b = tiers[c.dataIndex];
            return pct(c.raw) + " won (" + num(b.correct) + " of " + num(b.n) + " games)";
          } }) },
        scales: {
          x: { title: axisTitle("Model's win chance for its pick"), grid: { display: false } },
          y: { min: 0, max: 1, title: axisTitle("Picks that won"), ticks: { callback: tick } }
        }
      })
    });

    // ---- Calibration: what the model said against what happened ------------------------------------------------
    chart("calibrationChart", {
      type: "scatter",
      data: { datasets: [
        { label: "Model's picks", type: "line", showLine: true, borderColor: accent, backgroundColor: accent,
          borderWidth: 2, pointRadius: 6, pointHoverRadius: 8, pointHitRadius: 12, tension: 0,
          data: tiers.map(function (b) { return { x: b.predicted, y: b.observed, label: b.label, n: b.n }; }) },
        Object.assign({ label: "Perfect calibration", type: "line", data: [{ x: 0, y: 0 }, { x: 1, y: 1 }] }, dashed)
      ] },
      options: Object.assign({}, base, {
        interaction: { mode: "nearest", intersect: true },
        plugins: { legend: legend, tooltip: tooltip({
          label: function (c) {
            var r = c.raw;
            return r.n ? r.label + ": model said " + pct(r.x) + ", pick won " + pct(r.y) + " (" + num(r.n) + " games)"
              : "Perfect calibration";
          } }) },
        scales: {
          x: { type: "linear", min: 0, max: 1, title: axisTitle("Model said"), ticks: { callback: tick } },
          y: { min: 0, max: 1, title: axisTitle("Pick won"), ticks: { callback: tick } }
        }
      })
    });

    // ---- By month: bars called right, dashed home-team rate ---------------------------------------------------
    var months = data.months.filter(function (m) { return !m.small; });   // under 30 games: table only
    chart("monthChart", {
      type: "bar",
      data: { labels: months.map(function (m) { return monthName(m.month); }),
        datasets: [
          { label: "Called right", data: months.map(function (m) { return m.accuracy; }), backgroundColor: accent,
            borderRadius: 4, borderSkipped: "start", order: 2 },
          Object.assign({ label: "Home team every game", type: "line", order: 1,
            data: months.map(function (m) { return m.home_rate; }) }, dashed, { pointRadius: 3 })
        ] },
      options: Object.assign({}, base, {
        plugins: { legend: legend, tooltip: tooltip({
          label: function (c) {
            var m = months[c.dataIndex];
            return c.dataset.label + ": " + pct(c.raw) + (c.datasetIndex === 0 ? " of " + num(m.games) + " games" : "");
          } }) },
        scales: {
          x: { title: axisTitle("Month"), grid: { display: false } },
          y: { min: 0, max: 1, title: axisTitle("Share of games"), ticks: { callback: tick } }
        }
      })
    });

    // ---- By team ----------------------------------------------------------------------------------------------
    if (data.teams.length) {
      chart("teamChart", {
        type: "bar",
        data: { labels: data.teams.map(function (t) { return t.team; }),
          datasets: [{ label: "Called right", data: data.teams.map(function (t) { return t.accuracy; }),
            backgroundColor: accent, borderRadius: 4, borderSkipped: "start" }] },
        options: Object.assign({}, base, {
          indexAxis: "y",
          layout: { padding: { left: 8 } },     // the longest team name was clipped by a few pixels at the canvas edge
          interaction: { mode: "index", intersect: false, axis: "y" },
          plugins: { legend: { display: false }, tooltip: tooltip({
            label: function (c) {
              return pct(c.raw) + " of " + num(data.teams[c.dataIndex].games) + " games";
            },
            footer: function () { return "All teams: " + pct(data.overall); } }) },
          scales: {
            x: { min: 0, max: 1, title: axisTitle("Games called right"), ticks: { callback: tick } },
            y: { ticks: { font: { size: 12 } } }
          }
        })
      });
    }
  }
  document.addEventListener("DOMContentLoaded", draw);
  document.addEventListener("yunopuck:team", function () { setTimeout(draw, 0); });   // recolor for the new team
})();
