/**
 * app.js — Main frontend controller for CrowdPulse.
 *
 * Connects the ES6 API client, SSE real-time feed streaming, SVG network graph,
 * sentiment chart, ReportAgent viewer, and direct agent interview chat.
 */

import * as api from "./api.js";
import { renderSentimentChart } from "./chart.js";
import { renderNetworkGraph } from "./graph.js";

// ---------------------------------------------------------------------------
// Application State
// ---------------------------------------------------------------------------
const state = {
  simulations: [],
  activeSim: null,
  selectedGraphAgentId: null,
  activeChatAgentId: null,
  isStreaming: false,
};

// ---------------------------------------------------------------------------
// DOM Helpers & XSS-Safe Formatting
// ---------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function sentimentMeta(score) {
  const formatted = `${score >= 0 ? "+" : ""}${Number(score).toFixed(2)}`;
  if (score >= 0.25) return { cls: "pill-pos", label: `Positive ${formatted}` };
  if (score <= -0.25) return { cls: "pill-neg", label: `Negative ${formatted}` };
  return { cls: "pill-neu", label: `Neutral ${formatted}` };
}

function renderMarkdown(mdText) {
  if (!mdText || !mdText.trim()) {
    return `<p class="empty-hint">Run at least one round, then click <strong>Generate / Refresh Report</strong>.</p>`;
  }

  const lines = escapeHtml(mdText).split("\n");
  const html = [];
  let inList = false;

  const formatInline = (text) =>
    text
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      continue;
    }
    if (line.startsWith("### ")) {
      if (inList) { html.push("</ul>"); inList = false; }
      html.push(`<h3>${formatInline(line.slice(4))}</h3>`);
    } else if (line.startsWith("## ")) {
      if (inList) { html.push("</ul>"); inList = false; }
      html.push(`<h2>${formatInline(line.slice(3))}</h2>`);
    } else if (line.startsWith("# ")) {
      if (inList) { html.push("</ul>"); inList = false; }
      html.push(`<h2>${formatInline(line.slice(2))}</h2>`);
    } else if (line.startsWith("- ") || line.startsWith("* ")) {
      if (!inList) {
        html.push("<ul>");
        inList = true;
      }
      html.push(`<li>${formatInline(line.slice(2))}</li>`);
    } else {
      if (inList) { html.push("</ul>"); inList = false; }
      html.push(`<p>${formatInline(line)}</p>`);
    }
  }
  if (inList) html.push("</ul>");
  return html.join("\n");
}

let toastTimer = null;
function showToast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 4200);
}

function getLLMOptions() {
  return {
    api_key: $("api-key-input").value.trim() || null,
    model: $("model-select").value || null,
  };
}

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------
function showView(name) {
  $("view-create").classList.toggle("hidden", name !== "create");
  $("view-dashboard").classList.toggle("hidden", name !== "dashboard");
}

function renderSidebarSimList() {
  const container = $("sim-list");
  if (!state.simulations.length) {
    container.innerHTML = `<div class="empty-hint">No simulations yet.</div>`;
    return;
  }

  container.innerHTML = "";
  for (const sim of state.simulations) {
    const item = document.createElement("div");
    item.className = `sim-item ${state.activeSim?.id === sim.id ? "active" : ""}`;
    item.innerHTML = `
      <div class="sim-item-text">
        <div class="sim-item-title">${escapeHtml(sim.topic)}</div>
        <div class="sim-item-meta">Round ${sim.current_round} · ${sim.agent_count} agents</div>
      </div>
      <button class="sim-delete-btn" title="Delete simulation">✕</button>
    `;

    item.querySelector(".sim-item-text").addEventListener("click", () => openSimulation(sim.id));
    item.querySelector(".sim-delete-btn").addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        await api.deleteSimulation(sim.id);
        if (state.activeSim?.id === sim.id) {
          state.activeSim = null;
          showView("create");
        }
        await refreshSimulationList();
        showToast("Simulation deleted.");
      } catch (err) {
        showToast(err.message, true);
      }
    });
    container.appendChild(item);
  }
}

function renderDashboard() {
  const sim = state.activeSim;
  if (!sim) return;

  showView("dashboard");
  $("sim-topic-title").textContent = sim.topic;
  $("badge-round").textContent = `Round ${sim.current_round}`;
  $("badge-agents").textContent = `${sim.agents.length} Agents`;

  const avg =
    sim.agents.length > 0
      ? sim.agents.reduce((sum, a) => sum + a.sentiment, 0) / sim.agents.length
      : 0;
  const meta = sentimentMeta(avg);
  const sentBadge = $("badge-sentiment");
  sentBadge.className = `pill ${meta.cls}`;
  sentBadge.textContent = meta.label;

  renderFeed();
  renderMiniCast();
  renderSentimentChart($("sentiment-chart"), sim.sentiment_history);
  renderCastGrid();
  renderGraphPanel();
  $("report-content").innerHTML = renderMarkdown(sim.report);
  populateChatSelector();
}

function renderFeed() {
  const sim = state.activeSim;
  const feedEl = $("feed-list");
  const reversed = [...sim.posts].reverse();

  if (!reversed.length) {
    feedEl.innerHTML = `<div class="empty-hint">Click <strong>Run Next Round</strong> to start the simulation.</div>`;
    return;
  }

  feedEl.innerHTML = reversed
    .map((post) => {
      if (post.is_event) {
        return `
          <article class="post-card event-card">
            <div class="post-head">
              <div>
                <span class="post-author">⚡ ${escapeHtml(post.author_name)}</span>
                <span class="post-role">Round ${post.round_num}</span>
              </div>
              <span class="pill pill-neu">World Event</span>
            </div>
            <p class="post-body">${escapeHtml(post.content)}</p>
          </article>
        `;
      }
      const sm = sentimentMeta(post.sentiment);
      return `
        <article class="post-card">
          <div class="post-head">
            <div>
              <span class="post-author">${escapeHtml(post.author_name)}</span>
              <span class="post-role">${escapeHtml(post.author_role)} · Round ${post.round_num}</span>
            </div>
            <span class="pill ${sm.cls}">${sm.label}</span>
          </div>
          <p class="post-body">${escapeHtml(post.content)}</p>
        </article>
      `;
    })
    .join("");
}

function renderMiniCast() {
  const sim = state.activeSim;
  $("mini-cast-list").innerHTML = sim.agents
    .map((a) => {
      const sm = sentimentMeta(a.sentiment);
      return `
        <div class="mini-cast-row">
          <div>
            <strong>${escapeHtml(a.name)}</strong>
            <div class="muted" style="font-size:0.75rem">${escapeHtml(a.stance)}</div>
          </div>
          <span class="pill ${sm.cls}">${a.sentiment >= 0 ? "+" : ""}${a.sentiment.toFixed(2)}</span>
        </div>
      `;
    })
    .join("");
}

function renderCastGrid() {
  const sim = state.activeSim;
  $("cast-grid").innerHTML = sim.agents
    .map((a) => {
      const sm = sentimentMeta(a.sentiment);
      const memHtml = a.memory.length
        ? `<ul class="memory-list">${a.memory.map((m) => `<li>${escapeHtml(m)}</li>`).join("")}</ul>`
        : `<p class="empty-hint">No memories recorded yet.</p>`;

      return `
        <div class="agent-card">
          <div class="agent-card-top">
            <div>
              <strong>${escapeHtml(a.name)}</strong>
              <div class="muted">${escapeHtml(a.role)}</div>
            </div>
            <span class="pill ${sm.cls}">${sm.label}</span>
          </div>
          <span class="pill pill-accent">${escapeHtml(a.stance)}</span>
          <p class="muted">${escapeHtml(a.personality)}</p>
          <div>
            <div class="section-label" style="margin-bottom:6px">Memory Notebook</div>
            ${memHtml}
          </div>
        </div>
      `;
    })
    .join("");
}

function renderGraphPanel() {
  const sim = state.activeSim;
  renderNetworkGraph(
    $("network-graph"),
    sim.agents,
    sim.edges,
    state.selectedGraphAgentId,
    (agentId) => {
      state.selectedGraphAgentId = agentId;
      renderGraphPanel();
    }
  );

  const inspector = $("graph-inspector-body");
  const agent = sim.agents.find((a) => a.id === state.selectedGraphAgentId);
  if (!agent) {
    inspector.innerHTML = `<div class="empty-hint">Click any agent node on the graph to inspect their memories and jump into an interview.</div>`;
    return;
  }

  const sm = sentimentMeta(agent.sentiment);
  const memHtml = agent.memory.length
    ? `<ul class="memory-list">${agent.memory.map((m) => `<li>${escapeHtml(m)}</li>`).join("")}</ul>`
    : `<p class="empty-hint">No memories yet.</p>`;

  inspector.innerHTML = `
    <div style="display:flex;flex-direction:column;gap:10px">
      <div>
        <strong style="font-size:1.05rem">${escapeHtml(agent.name)}</strong>
        <div class="muted">${escapeHtml(agent.role)}</div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <span class="pill ${sm.cls}">${sm.label}</span>
        <span class="pill pill-accent">${escapeHtml(agent.stance)}</span>
      </div>
      <p class="muted">${escapeHtml(agent.personality)}</p>
      <div>
        <div class="section-label" style="margin-bottom:6px">Memories</div>
        ${memHtml}
      </div>
      <button id="btn-jump-interview" class="btn btn-primary btn-full">💬 Interview ${escapeHtml(agent.name)}</button>
    </div>
  `;

  $("btn-jump-interview").addEventListener("click", () => {
    state.activeChatAgentId = agent.id;
    switchTab("chat");
    $("chat-agent-select").value = String(agent.id);
    loadSelectedChatHistory();
  });
}

function populateChatSelector() {
  const sim = state.activeSim;
  const select = $("chat-agent-select");
  const previous = state.activeChatAgentId;

  select.innerHTML = sim.agents
    .map((a) => `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(a.role)})</option>`)
    .join("");

  if (previous && sim.agents.some((a) => a.id === previous)) {
    select.value = String(previous);
  } else if (sim.agents.length) {
    state.activeChatAgentId = sim.agents[0].id;
    select.value = String(sim.agents[0].id);
  }
}

async function loadSelectedChatHistory() {
  if (!state.activeSim || !state.activeChatAgentId) return;
  const box = $("chat-messages");
  box.innerHTML = `<div class="empty-hint">Loading transcript...</div>`;
  try {
    const history = await api.getChatHistory(state.activeSim.id, state.activeChatAgentId);
    renderChatMessages(history);
  } catch (err) {
    box.innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
  }
}

function renderChatMessages(history) {
  const box = $("chat-messages");
  if (!history.length) {
    box.innerHTML = `<div class="empty-hint">Start interviewing this character! Ask why they reacted the way they did.</div>`;
    return;
  }
  box.innerHTML = history
    .map((m) => `<div class="chat-bubble ${m.role}">${escapeHtml(m.content)}</div>`)
    .join("");
  box.scrollTop = box.scrollHeight;
}

// ---------------------------------------------------------------------------
// Actions & Events
// ---------------------------------------------------------------------------
function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((p) => {
    const isMatch = p.id === `tab-${tabName}`;
    p.classList.toggle("active", isMatch);
    p.classList.toggle("hidden", !isMatch);
  });
  if (tabName === "chat") {
    loadSelectedChatHistory();
  }
}

async function refreshSimulationList() {
  state.simulations = await api.listSimulations();
  renderSidebarSimList();
}

async function openSimulation(simId) {
  try {
    state.activeSim = await api.getSimulation(simId);
    state.selectedGraphAgentId = state.activeSim.agents[0]?.id || null;
    state.activeChatAgentId = state.activeSim.agents[0]?.id || null;
    renderSidebarSimList();
    renderDashboard();
    switchTab("feed");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleLaunchSimulation() {
  const topic = $("topic-input").value.trim();
  const agentCount = Number($("agent-count-input").value);
  if (topic.length < 5) {
    showToast("Please enter a scenario of at least 5 characters.", true);
    return;
  }

  const btn = $("btn-launch-sim");
  btn.disabled = true;
  btn.textContent = "⏳ Generating AI Cast...";
  try {
    const created = await api.createSimulation({
      topic,
      agent_count: agentCount,
      ...getLLMOptions(),
    });
    state.activeSim = created;
    state.selectedGraphAgentId = created.agents[0]?.id || null;
    state.activeChatAgentId = created.agents[0]?.id || null;
    await refreshSimulationList();
    renderDashboard();
    switchTab("feed");
    showToast(`World created with ${created.agents.length} AI personas!`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "✨ Generate Cast & Launch World";
  }
}

async function handleRunRound() {
  if (!state.activeSim || state.isStreaming) return;
  state.isStreaming = true;

  const btn = $("btn-run-round");
  const progressBox = $("stream-progress");
  const progressBar = $("stream-progress-bar");
  const progressText = $("stream-progress-text");
  const progressCount = $("stream-progress-count");

  btn.disabled = true;
  btn.textContent = "⏳ Streaming Round...";
  progressBox.classList.remove("hidden");
  progressBar.style.width = "5%";
  progressText.textContent = "Launching concurrent Gemini agents...";
  progressCount.textContent = `0 / ${state.activeSim.agents.length}`;

  try {
    await api.streamRound(state.activeSim.id, getLLMOptions(), (event) => {
      if (event.type === "round_start") {
        progressText.textContent = `Round ${event.round_num} started...`;
        progressCount.textContent = `0 / ${event.total_agents}`;
      } else if (event.type === "post") {
        state.activeSim.posts.push(event.post);
        if (event.edge) {
          state.activeSim.edges.push(event.edge);
        }
        if (event.agent) {
          const idx = state.activeSim.agents.findIndex((a) => a.id === event.agent.id);
          if (idx !== -1) state.activeSim.agents[idx] = event.agent;
        }
        const pct = Math.round((event.completed / event.total) * 100);
        progressBar.style.width = `${pct}%`;
        progressText.textContent = `${event.post.author_name} posted!`;
        progressCount.textContent = `${event.completed} / ${event.total}`;
        renderDashboard();
      } else if (event.type === "round_complete") {
        state.activeSim.current_round = event.round_num;
        state.activeSim.sentiment_history.push(event.sentiment_point);
        renderDashboard();
        refreshSimulationList();
        showToast(`Round ${event.round_num} complete!`);
      }
    });
  } catch (err) {
    showToast(err.message, true);
  } finally {
    state.isStreaming = false;
    btn.disabled = false;
    btn.textContent = "▶ Run Next Round";
    setTimeout(() => progressBox.classList.add("hidden"), 600);
  }
}

async function handleConfirmWhatIf() {
  const content = $("whatif-input").value.trim();
  if (!state.activeSim || content.length < 3) {
    showToast("Enter a short breaking news twist first.", true);
    return;
  }
  try {
    const post = await api.injectEvent(state.activeSim.id, content);
    state.activeSim.posts.push(post);
    $("whatif-input").value = "";
    $("whatif-modal").classList.add("hidden");
    renderDashboard();
    showToast("Breaking event injected! Click Run Next Round to watch reactions.");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleGenerateReport() {
  if (!state.activeSim) return;
  const btn = $("btn-generate-report");
  btn.disabled = true;
  btn.textContent = "⏳ Analyzing Simulation...";
  try {
    const res = await api.generateReport(state.activeSim.id, getLLMOptions());
    state.activeSim.report = res.report;
    $("report-content").innerHTML = renderMarkdown(res.report);
    showToast("Prediction report generated!");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "📝 Generate / Refresh Report";
  }
}

async function handleSendChat(e) {
  e.preventDefault();
  if (!state.activeSim || !state.activeChatAgentId) return;
  const input = $("chat-input");
  const question = input.value.trim();
  if (!question) return;

  const btn = $("btn-send-chat");
  input.value = "";
  btn.disabled = true;

  const box = $("chat-messages");
  const pending = document.createElement("div");
  pending.className = "chat-bubble user";
  pending.textContent = question;
  box.appendChild(pending);
  box.scrollTop = box.scrollHeight;

  try {
    const res = await api.sendChatMessage(state.activeSim.id, state.activeChatAgentId, {
      question,
      ...getLLMOptions(),
    });
    renderChatMessages(res.history);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    input.focus();
  }
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
async function init() {
  // Preset chips
  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("topic-input").value = chip.dataset.preset;
    });
  });

  $("agent-count-input").addEventListener("input", (e) => {
    $("agent-count-value").textContent = e.target.value;
  });

  $("btn-new-sim").addEventListener("click", () => {
    state.activeSim = null;
    renderSidebarSimList();
    showView("create");
  });

  $("btn-launch-sim").addEventListener("click", handleLaunchSimulation);
  $("btn-run-round").addEventListener("click", handleRunRound);
  $("btn-generate-report").addEventListener("click", handleGenerateReport);

  // What-If modal
  $("btn-open-whatif").addEventListener("click", () => $("whatif-modal").classList.remove("hidden"));
  $("btn-cancel-whatif").addEventListener("click", () => $("whatif-modal").classList.add("hidden"));
  $("btn-confirm-whatif").addEventListener("click", handleConfirmWhatIf);

  // Tabs
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => switchTab(tab.dataset.tab));
  });

  // Chat controls
  $("chat-agent-select").addEventListener("change", (e) => {
    state.activeChatAgentId = Number(e.target.value);
    loadSelectedChatHistory();
  });
  $("chat-form").addEventListener("submit", handleSendChat);

  // Check backend health & load saved simulations
  try {
    const health = await api.checkHealth();
    const statusEl = $("server-key-status");
    if (health.has_server_key) {
      statusEl.textContent = "✓ Server .env API key detected";
      statusEl.classList.remove("warn");
    } else {
      statusEl.textContent = "⚠ Paste your Gemini API key below";
      statusEl.classList.add("warn");
    }
    await refreshSimulationList();
  } catch (err) {
    showToast(`Could not reach backend: ${err.message}`, true);
  }
}

init();
