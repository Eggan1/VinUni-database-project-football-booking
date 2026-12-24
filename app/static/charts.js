// Small SVG charts for the reports page (no library needed).
// Usage: <div class="chart" data-chart='{"type":"bar","labels":[...],
//         "series":[{"name":"Revenue","values":[...]}],"unit":"₫"}'></div>
(function () {
  var NS = "http://www.w3.org/2000/svg";
  var COLORS = ["#257de0", "#f47230"];          // series 1 and 2
  var GRID = "#e5e7eb", TEXT = "#666666";

  function el(name, attrs, parent) {
    var node = document.createElementNS(NS, name);
    for (var key in attrs) node.setAttribute(key, attrs[key]);
    if (parent) parent.appendChild(node);
    return node;
  }

  function short(value, unit) {
    var text;
    if (Math.abs(value) >= 1e9) text = (value / 1e9).toFixed(1) + "B";
    else if (Math.abs(value) >= 1e6) text = (value / 1e6).toFixed(0) + "M";
    else if (Math.abs(value) >= 1e4) text = (value / 1e3).toFixed(0) + "K";
    else text = String(Math.round(value * 100) / 100);
    return unit ? text + " " + unit : text;
  }

  function full(value, unit) {
    var text = value.toLocaleString("en-US", { maximumFractionDigits: 2 });
    return unit ? text + " " + unit : text;
  }

  function niceMax(value) {
    if (value <= 0) return 1;
    var power = Math.pow(10, Math.floor(Math.log10(value)));
    var steps = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
    for (var i = 0; i < steps.length; i++) {
      if (steps[i] * power >= value) return steps[i] * power;
    }
    return 10 * power;
  }

  function draw(box) {
    var cfg = JSON.parse(box.getAttribute("data-chart"));
    box.textContent = "";
    var n = cfg.labels.length;
    if (!n) { box.textContent = "No data for this period."; return; }

    if (cfg.series.length > 1) {
      var legend = document.createElement("div");
      legend.className = "chart-legend";
      cfg.series.forEach(function (s, i) {
        var item = document.createElement("span");
        var swatch = document.createElement("i");
        swatch.style.background = COLORS[i];
        item.appendChild(swatch);
        item.appendChild(document.createTextNode(s.name));
        legend.appendChild(item);
      });
      box.appendChild(legend);
    }

    var W = Math.max(box.clientWidth, 320), H = 250;
    var m = { l: 58, r: 12, t: 10, b: 26 };
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    var svg = el("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H,
                          role: "img", "aria-label": cfg.title || "chart" }, box);
    var top = niceMax(Math.max.apply(null, cfg.series.map(function (s) {
      return Math.max.apply(null, s.values);
    })));
    function y(v) { return m.t + ph - (v / top) * ph; }

    for (var t = 0; t <= 4; t++) {
      var value = top * t / 4;
      el("line", { x1: m.l, x2: W - m.r, y1: y(value), y2: y(value),
                   stroke: GRID, "stroke-width": 1 }, svg);
      el("text", { x: m.l - 8, y: y(value) + 4, "text-anchor": "end",
                   "font-size": 11, fill: TEXT }, svg).textContent = short(value, cfg.unit);
    }

    var band = pw / n;
    var every = Math.ceil(n / Math.max(Math.floor(pw / 64), 1));
    cfg.labels.forEach(function (label, i) {
      if (i % every) return;
      el("text", { x: m.l + band * (i + 0.5), y: H - 8, "text-anchor": "middle",
                   "font-size": 11, fill: TEXT }, svg).textContent = label;
    });

    if (cfg.type === "bar") {
      var k = cfg.series.length;
      var width = Math.min((band * 0.72 - 2 * (k - 1)) / k, 28);
      cfg.series.forEach(function (s, si) {
        s.values.forEach(function (v, i) {
          var x = m.l + band * (i + 0.5) - (k * width + 2 * (k - 1)) / 2 + si * (width + 2);
          var h = Math.max(y(0) - y(v), 0), r = Math.min(4, width / 2, h);
          el("path", { fill: COLORS[si], d:
            "M" + x + "," + y(0) + "V" + (y(v) + r) + "Q" + x + "," + y(v) + " " + (x + r) + "," + y(v) +
            "H" + (x + width - r) + "Q" + (x + width) + "," + y(v) + " " + (x + width) + "," + (y(v) + r) +
            "V" + y(0) + "Z" }, svg);
        });
      });
    } else {
      cfg.series.forEach(function (s, si) {
        var points = s.values.map(function (v, i) {
          return (m.l + band * (i + 0.5)) + "," + y(v);
        }).join(" ");
        el("polyline", { points: points, fill: "none", stroke: COLORS[si],
                         "stroke-width": 2, "stroke-linejoin": "round" }, svg);
      });
    }

    // Hover: a marker on the nearest column and a tooltip with every series.
    var marker = el("line", { y1: m.t, y2: m.t + ph, stroke: "#9ca3af",
                              "stroke-width": 1, visibility: "hidden" }, svg);
    var tip = document.createElement("div");
    tip.className = "chart-tip";
    tip.hidden = true;
    box.appendChild(tip);
    var catcher = el("rect", { x: m.l, y: m.t, width: pw, height: ph,
                               fill: "transparent" }, svg);
    catcher.addEventListener("mousemove", function (event) {
      var bounds = svg.getBoundingClientRect();
      var i = Math.min(n - 1, Math.max(0, Math.floor((event.clientX - bounds.left - m.l) / band)));
      var cx = m.l + band * (i + 0.5);
      marker.setAttribute("x1", cx);
      marker.setAttribute("x2", cx);
      marker.setAttribute("visibility", cfg.type === "bar" ? "hidden" : "visible");
      tip.textContent = "";
      var head = document.createElement("b");
      head.textContent = cfg.labels[i];
      tip.appendChild(head);
      cfg.series.forEach(function (s) {
        var line = document.createElement("div");
        line.textContent = s.name + ": " + full(s.values[i], cfg.unit);
        tip.appendChild(line);
      });
      tip.hidden = false;
      var left = cx + 12;
      if (left + tip.offsetWidth > W) left = cx - tip.offsetWidth - 12;
      tip.style.left = left + "px";
      tip.style.top = (svg.offsetTop + m.t + 4) + "px";
    });
    catcher.addEventListener("mouseleave", function () {
      tip.hidden = true;
      marker.setAttribute("visibility", "hidden");
    });
  }

  function drawAll() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-chart]"), draw);
  }
  window.addEventListener("DOMContentLoaded", drawAll);
  var timer;
  window.addEventListener("resize", function () {
    clearTimeout(timer);
    timer = setTimeout(drawAll, 150);
  });
})();
