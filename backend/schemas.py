"""Pydantic schemas for API payloads, domain entities, and LLM JSON validation."""

from typing import Literal
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Domain Models
# ---------------------------------------------------------------------------
class Agent(BaseModel):
    id: int
    simulation_id: str
    name: str
    role: str
    personality: str
    stance: str
    sentiment: float = Field(default=0.0, ge=-1.0, le=1.0)
    memory: list[str] = Field(default_factory=list)


class Post(BaseModel):
    id: int
    simulation_id: str
    round_num: int
    author_id: int | None = None
    author_name: str
    author_role: str
    content: str
    sentiment: float = Field(default=0.0, ge=-1.0, le=1.0)
    is_event: bool = False
    created_at: str = ""


class InteractionEdge(BaseModel):
    """Directed edge between two agents captured during a round."""

    id: int
    simulation_id: str
    round_num: int
    source_id: int
    target_id: int
    relation: Literal["agrees", "disagrees", "replies"] = "replies"


class SentimentPoint(BaseModel):
    round_num: int
    avg_sentiment: float


class SimulationSummary(BaseModel):
    id: str
    topic: str
    current_round: int
    agent_count: int
    post_count: int
    avg_sentiment: float
    created_at: str


class SimulationDetail(BaseModel):
    id: str
    topic: str
    current_round: int
    report: str = ""
    created_at: str
    agents: list[Agent]
    posts: list[Post]
    edges: list[InteractionEdge]
    sentiment_history: list[SentimentPoint]


# ---------------------------------------------------------------------------
# API Request / Response Models
# ---------------------------------------------------------------------------
class CreateSimulationRequest(BaseModel):
    topic: str = Field(..., min_length=5, max_length=2000)
    agent_count: int = Field(default=6, ge=3, le=15)
    api_key: str | None = None
    model: str | None = None


class RunRoundRequest(BaseModel):
    api_key: str | None = None
    model: str | None = None


class InjectEventRequest(BaseModel):
    content: str = Field(..., min_length=3, max_length=1000)


class ReportRequest(BaseModel):
    api_key: str | None = None
    model: str | None = None


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    api_key: str | None = None
    model: str | None = None


class ChatResponse(BaseModel):
    agent_id: int
    agent_name: str
    answer: str
    history: list[ChatMessage]


# ---------------------------------------------------------------------------
# Structured LLM Output Schemas (validated directly against Gemini JSON)
# ---------------------------------------------------------------------------
class GeneratedAgentSchema(BaseModel):
    name: str
    role: str
    personality: str
    stance: str
    sentiment: float = Field(default=0.0, ge=-1.0, le=1.0)
    initial_thought: str = ""


class GeneratedCastSchema(BaseModel):
    agents: list[GeneratedAgentSchema]


class AgentTurnSchema(BaseModel):
    post: str
    new_sentiment: float = Field(default=0.0, ge=-1.0, le=1.0)
    new_stance: str
    memory_note: str = ""
    target_name: str | None = None
    relation: Literal["agrees", "disagrees", "replies"] | None = None
