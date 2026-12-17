/**
 * api.js — Thin ES6 HTTP & Server-Sent Events (SSE) client for the FastAPI backend.
 */

async function request(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = body.detail || detail;
    } catch {
      // ignore JSON parse failure on non-JSON error responses
    }
    throw new Error(detail);
  }
  return res.json();
}

export function checkHealth() {
  return request("/api/health");
}

export function listSimulations() {
  return request("/api/simulations");
}

export function getSimulation(simId) {
  return request(`/api/simulations/${encodeURIComponent(simId)}`);
}

export function createSimulation({ topic, agent_count, api_key, model }) {
  return request("/api/simulations", {
    method: "POST",
    body: JSON.stringify({ topic, agent_count, api_key: api_key || null, model: model || null }),
  });
}

export function deleteSimulation(simId) {
  return request(`/api/simulations/${encodeURIComponent(simId)}`, { method: "DELETE" });
}

export function injectEvent(simId, content) {
  return request(`/api/simulations/${encodeURIComponent(simId)}/events`, {
    method: "POST",
    body: JSON.stringify({ content }),
  });
}

export function generateReport(simId, { api_key, model }) {
  return request(`/api/simulations/${encodeURIComponent(simId)}/report`, {
    method: "POST",
    body: JSON.stringify({ api_key: api_key || null, model: model || null }),
  });
}

export function getChatHistory(simId, agentId) {
  return request(`/api/simulations/${encodeURIComponent(simId)}/agents/${agentId}/chat`);
}

export function sendChatMessage(simId, agentId, { question, api_key, model }) {
  return request(`/api/simulations/${encodeURIComponent(simId)}/agents/${agentId}/chat`, {
    method: "POST",
    body: JSON.stringify({ question, api_key: api_key || null, model: model || null }),
  });
}

/**
 * Stream a simulation round over SSE using Fetch + ReadableStream so API keys
 * stay in the POST body instead of leaking into query parameters.
 */
export async function streamRound(simId, { api_key, model }, onEvent) {
  const res = await fetch(`/api/simulations/${encodeURIComponent(simId)}/rounds/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: api_key || null, model: model || null }),
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = body.detail || detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() || "";

    for (const frame of frames) {
      const line = frame
        .split("\n")
        .find((l) => l.startsWith("data:"));
      if (!line) continue;

      const jsonText = line.slice(5).trim();
      if (!jsonText) continue;

      const payload = JSON.parse(jsonText);
      if (payload.type === "error") {
        throw new Error(payload.message || "Streaming error");
      }
      onEvent(payload);
    }
  }
}
