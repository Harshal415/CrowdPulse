# CrowdPulse 🌊

**CrowdPulse** is an open-source, multi-agent social simulation engine built with **Python (FastAPI)** and **Vanilla ES6 JavaScript**.

Feed in any real-world scenario—a policy change, product launch, PR crisis, or breaking news—and CrowdPulse automatically generates a diverse cast of AI personas powered by **Google Gemini**. Agents read a shared social feed, react concurrently across rounds, form memories, interact with each other, and evolve their opinions in real time.

---

## Key Features

- **Autonomous Cast Generation:** Automatically creates diverse personas with distinct roles, personalities, initial stances, and sentiment scores from any plain-text scenario.
- **Concurrent Multi-Agent Simulation (`asyncio`):** Runs multiple AI agents asynchronously per round with automatic rate-limit backoff and strict Pydantic schema validation.
- **Real-Time Streaming (SSE):** Streams each agent's post live to the browser via Server-Sent Events as it is generated.
- **Interactive Relationship Graph (SVG):** Visualizes who agrees, disagrees, or replies to whom, with nodes color-coded by live sentiment.
- **"What-If" Event Injection:** Pause between rounds to drop breaking news or counterfactual twists into the world and observe how crowd opinion shifts.
- **ReportAgent & Direct Interviews:** Generates a structured Markdown prediction report and lets you interview any simulated character directly using their accumulated memory.
- **SQLite Persistence:** Saves every simulation, agent memory, post, and interaction edge locally in SQLite.

---

## Architecture

```mermaid
flowchart LR
    UI["Frontend (ES6 JS / HTML / CSS)"] <-->|"REST + SSE Streaming"| API["Backend (FastAPI + asyncio)"]
    API --> Engine["Simulation Engine"]
    Engine <-->|"Structured JSON"| Gemini["Google Gemini API"]
    Engine <--> DB[("SQLite Database")]
```

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, `asyncio` |
| **Frontend** | Modular Vanilla ES6 JavaScript, HTML5, CSS3, Custom SVG Graph & Charts |
| **Database** | SQLite (`sqlite3`) |
| **LLM Engine** | Google Gemini API (`google-genai`) |
| **Testing & Ops** | `pytest`, `httpx`, Docker & Docker Compose |

---

## Quick Start

### 1. Clone & Install
```bash
git clone https://github.com/Harshal415/CrowdPulse.git
cd CrowdPulse
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Your Gemini API Key
```bash
cp .env.example .env
# Add your GEMINI_API_KEY inside .env
```

### 3. Run the Server
```bash
uvicorn backend.main:app --reload
```
Open **`http://localhost:8000`** in your browser.

### Or Run with Docker
```bash
docker compose up --build
```

---

## License

Released under the [MIT License](LICENSE).
