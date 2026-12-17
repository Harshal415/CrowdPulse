/**
 * graph.js — Interactive SVG relationship network graph (zero external dependencies).
 *
 * Displays AI personas as sentiment-colored nodes and directed Bezier edges showing
 * who agreed with, disagreed with, or replied to whom across rounds.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

function sentimentColor(score) {
  if (score >= 0.25) return "#34d399";
  if (score <= -0.25) return "#fb7185";
  return "#fbbf24";
}

function relationColor(relation) {
  if (relation === "agrees") return "#34d399";
  if (relation === "disagrees") return "#fb7185";
  return "#38bdf8";
}

function initials(name) {
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function renderNetworkGraph(container, agents, edges, selectedAgentId, onSelectAgent) {
  container.innerHTML = "";
  if (!agents.length) {
    container.innerHTML = `<div class="empty-hint">No agents to visualize yet.</div>`;
    return;
  }

  const width = 640;
  const height = 460;
  const cx = width / 2;
  const cy = height / 2 - 12;
  const radius = Math.min(width, height) * 0.34;

  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}` });

  // Arrowhead markers for each relationship type
  const defs = svgEl("defs");
  for (const [rel, color] of [
    ["agrees", "#34d399"],
    ["disagrees", "#fb7185"],
    ["replies", "#38bdf8"],
  ]) {
    const marker = svgEl("marker", {
      id: `arrow-${rel}`,
      viewBox: "0 0 10 10",
      refX: 24,
      refY: 5,
      markerWidth: 6,
      markerHeight: 6,
      orient: "auto-start-reverse",
    });
    marker.appendChild(svgEl("path", { d: "M 0 1 L 10 5 L 0 9 z", fill: color }));
    defs.appendChild(marker);
  }
  svg.appendChild(defs);

  // Place nodes evenly around a circle
  const positions = new Map();
  agents.forEach((agent, i) => {
    const angle = (2 * Math.PI * i) / agents.length - Math.PI / 2;
    positions.set(agent.id, {
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle),
    });
  });

  // Draw directed interaction edges (curved so mutual pairs don't overlap)
  const edgeLayer = svgEl("g");
  const pairCount = new Map();
  edges.forEach((edge) => {
    const src = positions.get(edge.source_id);
    const dst = positions.get(edge.target_id);
    if (!src || !dst) return;

    const key = `${edge.source_id}->${edge.target_id}`;
    const idx = pairCount.get(key) || 0;
    pairCount.set(key, idx + 1);

    const mx = (src.x + dst.x) / 2;
    const my = (src.y + dst.y) / 2;
    const dx = dst.x - src.x;
    const dy = dst.y - src.y;
    const len = Math.hypot(dx, dy) || 1;
    const curveOffset = 22 + idx * 14;
    const qx = mx - (dy / len) * curveOffset;
    const qy = my + (dx / len) * curveOffset;

    const color = relationColor(edge.relation);
    const path = svgEl("path", {
      d: `M ${src.x} ${src.y} Q ${qx} ${qy} ${dst.x} ${dst.y}`,
      fill: "none",
      stroke: color,
      "stroke-width": 1.8,
      "stroke-opacity": 0.72,
      "marker-end": `url(#arrow-${edge.relation})`,
    });
    edgeLayer.appendChild(path);
  });
  svg.appendChild(edgeLayer);

  // Draw clickable agent nodes
  const nodeLayer = svgEl("g");
  agents.forEach((agent) => {
    const pos = positions.get(agent.id);
    const color = sentimentColor(agent.sentiment);
    const isSelected = agent.id === selectedAgentId;

    const group = svgEl("g", { style: "cursor: pointer;" });
    group.addEventListener("click", () => onSelectAgent(agent.id));

    if (isSelected) {
      group.appendChild(
        svgEl("circle", {
          cx: pos.x,
          cy: pos.y,
          r: 28,
          fill: "none",
          stroke: "#38bdf8",
          "stroke-width": 2.5,
          "stroke-dasharray": "4 3",
        })
      );
    }

    group.appendChild(
      svgEl("circle", {
        cx: pos.x,
        cy: pos.y,
        r: 21,
        fill: "#11182b",
        stroke: color,
        "stroke-width": 3,
      })
    );

    const initText = svgEl("text", {
      x: pos.x,
      y: pos.y + 4,
      "text-anchor": "middle",
      fill: "#f8fafc",
      "font-size": 12,
      "font-weight": 700,
    });
    initText.textContent = initials(agent.name);
    group.appendChild(initText);

    const nameLabel = svgEl("text", {
      x: pos.x,
      y: pos.y + 37,
      "text-anchor": "middle",
      fill: "#cbd5e1",
      "font-size": 11,
      "font-weight": 600,
    });
    const shortName = agent.name.length > 16 ? `${agent.name.slice(0, 15)}…` : agent.name;
    nameLabel.textContent = shortName;
    group.appendChild(nameLabel);

    nodeLayer.appendChild(group);
  });
  svg.appendChild(nodeLayer);

  // Legend at the bottom
  const legendItems = [
    { label: "Agrees", color: "#34d399" },
    { label: "Disagrees", color: "#fb7185" },
    { label: "Replies", color: "#38bdf8" },
  ];
  const legendGroup = svgEl("g", { transform: `translate(${width / 2 - 135}, ${height - 16})` });
  legendItems.forEach((item, idx) => {
    const x = idx * 96;
    legendGroup.appendChild(svgEl("circle", { cx: x, cy: -4, r: 4.5, fill: item.color }));
    const txt = svgEl("text", { x: x + 10, y: 0, fill: "#94a3b8", "font-size": 11 });
    txt.textContent = item.label;
    legendGroup.appendChild(txt);
  });
  svg.appendChild(legendGroup);

  container.appendChild(svg);
}
