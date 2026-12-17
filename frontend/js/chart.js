/**
 * chart.js — Lightweight SVG Sentiment-Over-Rounds line chart.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

export function renderSentimentChart(container, history) {
  container.innerHTML = "";
  if (!history || !history.length) {
    container.innerHTML = `<div class="empty-hint">No sentiment data yet.</div>`;
    return;
  }

  const width = 300;
  const height = 165;
  const pad = { top: 18, right: 16, bottom: 26, left: 34 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, width: "100%", height: "165" });

  const xFor = (idx) => {
    if (history.length === 1) return pad.left + plotW / 2;
    return pad.left + (idx / (history.length - 1)) * plotW;
  };
  const yFor = (val) => {
    const clamped = Math.max(-1, Math.min(1, val));
    return pad.top + ((1 - clamped) / 2) * plotH;
  };

  // Horizontal grid lines (+1, 0, -1)
  for (const tick of [1, 0, -1]) {
    const y = yFor(tick);
    svg.appendChild(
      svgEl("line", {
        x1: pad.left,
        y1: y,
        x2: width - pad.right,
        y2: y,
        stroke: tick === 0 ? "#475569" : "#1e293b",
        "stroke-dasharray": tick === 0 ? "4 3" : "none",
        "stroke-width": 1,
      })
    );
    const label = svgEl("text", {
      x: pad.left - 6,
      y: y + 3,
      "text-anchor": "end",
      fill: "#64748b",
      "font-size": 9.5,
    });
    label.textContent = tick > 0 ? "+1" : String(tick);
    svg.appendChild(label);
  }

  // Build polyline points
  const coords = history.map((pt, i) => ({
    x: xFor(i),
    y: yFor(pt.avg_sentiment),
    round: pt.round_num,
    val: pt.avg_sentiment,
  }));

  if (coords.length > 1) {
    const pointsStr = coords.map((c) => `${c.x},${c.y}`).join(" ");
    svg.appendChild(
      svgEl("polyline", {
        points: pointsStr,
        fill: "none",
        stroke: "#38bdf8",
        "stroke-width": 2.4,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      })
    );
  }

  // Dots + Round labels
  coords.forEach((c) => {
    const dotColor = c.val >= 0.25 ? "#34d399" : c.val <= -0.25 ? "#fb7185" : "#fbbf24";
    svg.appendChild(
      svgEl("circle", {
        cx: c.x,
        cy: c.y,
        r: 4.5,
        fill: dotColor,
        stroke: "#090e1a",
        "stroke-width": 1.5,
      })
    );

    const xLabel = svgEl("text", {
      x: c.x,
      y: height - 8,
      "text-anchor": "middle",
      fill: "#94a3b8",
      "font-size": 9.5,
    });
    xLabel.textContent = `R${c.round}`;
    svg.appendChild(xLabel);
  });

  container.appendChild(svg);
}
