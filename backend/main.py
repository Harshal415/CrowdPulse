"""FastAPI REST & Server-Sent Events (SSE) API for CrowdPulse."""

import json
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.config import settings
from backend.database import Database
from backend.engine import SimulationEngine
from backend.llm import GeminiClient, LLMError
from backend.schemas import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    CreateSimulationRequest,
    InjectEventRequest,
    Post,
    ReportRequest,
    RunRoundRequest,
    SimulationDetail,
    SimulationSummary,
)


def create_app(
    db: Database | None = None,
    llm: GeminiClient | None = None,
) -> FastAPI:
    """Application factory enabling clean dependency injection in tests."""
    app = FastAPI(
        title="CrowdPulse API",
        description="Multi-agent social simulation engine with SSE streaming and SQLite persistence.",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    database = db or Database()
    gemini = llm or GeminiClient()
    engine = SimulationEngine(database, gemini)

    # -----------------------------------------------------------------------
    # API Routes
    # -----------------------------------------------------------------------
    @app.get("/api/health")
    async def health():
        return {
            "status": "ok",
            "default_model": settings.gemini_model,
            "has_server_key": bool(settings.gemini_api_key.strip()),
        }

    @app.get("/api/simulations", response_model=list[SimulationSummary])
    async def list_simulations():
        return database.list_simulations()

    @app.post("/api/simulations", response_model=SimulationDetail, status_code=201)
    async def create_simulation(req: CreateSimulationRequest):
        try:
            return await engine.create_simulation(
                topic=req.topic,
                agent_count=req.agent_count,
                api_key=req.api_key,
                model=req.model,
            )
        except LLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/simulations/{sim_id}", response_model=SimulationDetail)
    async def get_simulation(sim_id: str):
        sim = database.get_simulation(sim_id)
        if not sim:
            raise HTTPException(status_code=404, detail="Simulation not found.")
        return sim

    @app.delete("/api/simulations/{sim_id}")
    async def delete_simulation(sim_id: str):
        if not database.delete_simulation(sim_id):
            raise HTTPException(status_code=404, detail="Simulation not found.")
        return {"deleted": True, "id": sim_id}

    @app.post("/api/simulations/{sim_id}/rounds/stream")
    async def stream_round(sim_id: str, req: RunRoundRequest):
        """Stream agent posts and relationship edges in real time via SSE."""
        if not database.get_simulation(sim_id):
            raise HTTPException(status_code=404, detail="Simulation not found.")

        async def event_generator() -> AsyncIterator[str]:
            try:
                async for payload in engine.stream_round(
                    sim_id=sim_id,
                    api_key=req.api_key,
                    model=req.model,
                ):
                    yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            except Exception as exc:
                error_event = {"type": "error", "message": str(exc)}
                yield f"data: {json.dumps(error_event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/simulations/{sim_id}/events", response_model=Post, status_code=201)
    async def inject_event(sim_id: str, req: InjectEventRequest):
        try:
            return engine.inject_event(sim_id, req.content)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/simulations/{sim_id}/report")
    async def generate_report(sim_id: str, req: ReportRequest):
        try:
            report = await engine.generate_report(
                sim_id=sim_id,
                api_key=req.api_key,
                model=req.model,
            )
            return {"report": report}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except LLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/simulations/{sim_id}/agents/{agent_id}/chat", response_model=list[ChatMessage])
    async def get_chat_history(sim_id: str, agent_id: int):
        if not database.get_agent(sim_id, agent_id):
            raise HTTPException(status_code=404, detail="Agent not found.")
        return database.get_chat_history(sim_id, agent_id)

    @app.post("/api/simulations/{sim_id}/agents/{agent_id}/chat", response_model=ChatResponse)
    async def chat_with_agent(sim_id: str, agent_id: int, req: ChatRequest):
        try:
            return await engine.chat_with_agent(
                sim_id=sim_id,
                agent_id=agent_id,
                question=req.question,
                api_key=req.api_key,
                model=req.model,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except LLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # -----------------------------------------------------------------------
    # Static Frontend Serving (ES6 JS / CSS / HTML)
    # -----------------------------------------------------------------------
    frontend_dir = settings.frontend_dir
    if frontend_dir.exists():
        css_dir = frontend_dir / "css"
        js_dir = frontend_dir / "js"
        if css_dir.exists():
            app.mount("/css", StaticFiles(directory=css_dir), name="css")
        if js_dir.exists():
            app.mount("/js", StaticFiles(directory=js_dir), name="js")

        @app.get("/", include_in_schema=False)
        async def serve_index():
            index_file = frontend_dir / "index.html"
            if index_file.exists():
                return FileResponse(index_file)
            return {"message": "CrowdPulse API is running. Visit /docs for interactive OpenAPI docs."}

    return app


app = create_app()
