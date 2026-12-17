"""Concurrent multi-agent social simulation engine with SSE streaming and graph edges."""

import asyncio
from typing import AsyncIterator

from backend.database import Database
from backend.llm import GeminiClient
from backend.schemas import (
    Agent,
    AgentTurnSchema,
    ChatResponse,
    GeneratedCastSchema,
    Post,
    SimulationDetail,
)


def _format_feed(posts: list[Post], max_posts: int = 14) -> str:
    recent = posts[-max_posts:]
    if not recent:
        return "(No posts yet)"
    lines: list[str] = []
    for p in recent:
        if p.is_event:
            lines.append(f"[Round {p.round_num} | BREAKING EVENT] {p.content}")
        else:
            lines.append(f"[Round {p.round_num} | {p.author_name} ({p.author_role})]: {p.content}")
    return "\n".join(lines)


def _match_target_agent(target_name: str | None, source_id: int, agents: list[Agent]) -> int | None:
    """Resolve an LLM-returned character name to an existing agent ID (never self)."""
    if not target_name:
        return None
    needle = target_name.strip().lower()
    if not needle:
        return None
    for agent in agents:
        if agent.id == source_id:
            continue
        candidate = agent.name.strip().lower()
        if candidate == needle or needle in candidate or candidate in needle:
            return agent.id
    return None


class SimulationEngine:
    """Orchestrates cast generation, async simulation rounds, reports, and agent interviews."""

    def __init__(self, db: Database, llm: GeminiClient):
        self.db = db
        self.llm = llm

    async def create_simulation(
        self,
        topic: str,
        agent_count: int = 6,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> SimulationDetail:
        system_prompt = (
            "You design realistic, diverse personas for a social simulation engine. "
            "Ensure a mix of viewpoints—supporters, critics, skeptics, insiders, everyday citizens, "
            "experts, or journalists—so authentic debate and persuasion can unfold."
        )
        user_message = f"""
Scenario:
{topic}

Generate exactly {agent_count} distinct people who would react to this scenario on social media.
Return strictly JSON matching:
{{
  "agents": [
    {{
      "name": "Full Name",
      "role": "Short Identity / Job Title",
      "personality": "1-2 sentences describing tone, habits, and worldview.",
      "stance": "Short stance label (e.g. Strongly Supportive, Angry Critic, Skeptical)",
      "sentiment": 0.0,
      "initial_thought": "One sentence describing their starting belief."
    }}
  ]
}}
Rules:
- "sentiment" must be a float between -1.0 (very negative) and 1.0 (very positive).
- Names must be unique and realistic.
"""
        cast = await self.llm.generate_json(
            system_prompt,
            user_message,
            GeneratedCastSchema,
            api_key=api_key,
            model=model,
            temperature=0.8,
        )
        return self.db.create_simulation(topic=topic.strip(), generated_agents=cast.agents[:agent_count])

    async def _run_agent_turn(
        self,
        topic: str,
        agent: Agent,
        all_agents: list[Agent],
        recent_feed: str,
        round_num: int,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> tuple[Agent, AgentTurnSchema]:
        other_names = [a.name for a in all_agents if a.id != agent.id]
        memories = "\n".join(f"- {m}" for m in agent.memory[-5:]) or "- (No memories yet)"

        system_prompt = (
            f"You are role-playing as {agent.name} ({agent.role}).\n"
            f"Personality: {agent.personality}\n"
            f"Current stance: {agent.stance} (sentiment: {agent.sentiment:+.2f})\n"
            "Write natural, punchy social media posts (1-3 sentences). Stay completely in character. "
            "Engage directly with other participants by name when responding to their arguments."
        )
        user_message = f"""
Original Scenario:
{topic}

Your Memory So Far:
{memories}

Other Active People in This World:
{", ".join(other_names)}

Recent Social Media Feed (Entering Round {round_num}):
{recent_feed}

Decide how {agent.name} reacts in Round {round_num}. Return strictly JSON:
{{
  "post": "Your 1-3 sentence social media post.",
  "new_sentiment": 0.0,
  "new_stance": "Short updated stance label",
  "memory_note": "One short sentence summarizing what you now believe or observed.",
  "target_name": "Exact name of one other person you are reacting to, or null if addressing everyone",
  "relation": "agrees" | "disagrees" | "replies" | null
}}
"""
        turn = await self.llm.generate_json(
            system_prompt,
            user_message,
            AgentTurnSchema,
            api_key=api_key,
            model=model,
            temperature=0.85,
        )
        return agent, turn

    async def stream_round(
        self,
        sim_id: str,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> AsyncIterator[dict]:
        """Run all agents concurrently for one round and yield SSE events as each finishes."""
        sim = self.db.get_simulation(sim_id)
        if not sim:
            raise ValueError(f"Simulation '{sim_id}' not found.")

        next_round = sim.current_round + 1
        recent_feed = _format_feed(sim.posts, max_posts=14)

        yield {
            "type": "round_start",
            "round_num": next_round,
            "total_agents": len(sim.agents),
        }

        tasks = [
            asyncio.create_task(
                self._run_agent_turn(
                    topic=sim.topic,
                    agent=agent,
                    all_agents=sim.agents,
                    recent_feed=recent_feed,
                    round_num=next_round,
                    api_key=api_key,
                    model=model,
                )
            )
            for agent in sim.agents
        ]

        updated_sentiments: list[float] = []
        completed = 0

        for finished in asyncio.as_completed(tasks):
            agent, turn = await finished
            completed += 1

            clamped_sentiment = max(-1.0, min(1.0, float(turn.new_sentiment)))
            updated_sentiments.append(clamped_sentiment)

            new_memory = list(agent.memory)
            if turn.memory_note.strip():
                new_memory.append(f"Round {next_round}: {turn.memory_note.strip()}")

            # Persist post and updated agent state
            post = self.db.add_post(
                sim_id=sim_id,
                round_num=next_round,
                author_id=agent.id,
                author_name=agent.name,
                author_role=agent.role,
                content=turn.post.strip(),
                sentiment=clamped_sentiment,
                is_event=False,
            )
            self.db.update_agent_state(
                agent_id=agent.id,
                stance=turn.new_stance.strip() or agent.stance,
                sentiment=clamped_sentiment,
                memory=new_memory,
            )

            # Capture directed interaction edge for the live network graph
            edge_payload = None
            target_id = _match_target_agent(turn.target_name, agent.id, sim.agents)
            if target_id is not None:
                relation = turn.relation or "replies"
                edge = self.db.add_edge(
                    sim_id=sim_id,
                    round_num=next_round,
                    source_id=agent.id,
                    target_id=target_id,
                    relation=relation,
                )
                edge_payload = edge.model_dump()

            updated_agent = self.db.get_agent(sim_id, agent.id)
            yield {
                "type": "post",
                "completed": completed,
                "total": len(sim.agents),
                "post": post.model_dump(),
                "agent": updated_agent.model_dump() if updated_agent else agent.model_dump(),
                "edge": edge_payload,
            }

        avg_sentiment = sum(updated_sentiments) / len(updated_sentiments) if updated_sentiments else 0.0
        point = self.db.record_round_completion(sim_id, next_round, avg_sentiment)

        yield {
            "type": "round_complete",
            "round_num": next_round,
            "sentiment_point": point.model_dump(),
        }

    def inject_event(self, sim_id: str, content: str) -> Post:
        sim = self.db.get_simulation(sim_id)
        if not sim:
            raise ValueError(f"Simulation '{sim_id}' not found.")
        return self.db.add_post(
            sim_id=sim_id,
            round_num=sim.current_round,
            author_id=None,
            author_name="BREAKING NEWS",
            author_role="What-If Injection",
            content=content.strip(),
            sentiment=0.0,
            is_event=True,
        )

    async def generate_report(
        self,
        sim_id: str,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> str:
        sim = self.db.get_simulation(sim_id)
        if not sim:
            raise ValueError(f"Simulation '{sim_id}' not found.")

        agent_lines = "\n".join(
            f"- {a.name} ({a.role}): Final stance = {a.stance}, Sentiment = {a.sentiment:+.2f}"
            for a in sim.agents
        )
        timeline = _format_feed(sim.posts, max_posts=100)
        sentiment_curve = ", ".join(
            f"R{pt.round_num}: {pt.avg_sentiment:+.2f}" for pt in sim.sentiment_history
        )

        system_prompt = (
            "You are ReportAgent, an objective social-dynamics analyst. "
            "Synthesize multi-agent simulation logs into an executive-ready Markdown prediction report."
        )
        user_message = f"""
Scenario:
{sim.topic}

Average Crowd Sentiment Over Rounds:
{sentiment_curve}

Final Agent States:
{agent_lines}

Simulation Timeline:
{timeline}

Write a concise, insightful Markdown report with these exact sections:
## Executive Summary
## Sentiment Trajectory & Polarization
## Key Flashpoints & Influential Voices
## Emerging Risks & Blind Spots
## Strategic Recommendations
"""
        report = await self.llm.generate_text(
            system_prompt,
            user_message,
            api_key=api_key,
            model=model,
            temperature=0.45,
        )
        self.db.save_report(sim_id, report)
        return report

    async def chat_with_agent(
        self,
        sim_id: str,
        agent_id: int,
        question: str,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> ChatResponse:
        sim = self.db.get_simulation(sim_id)
        if not sim:
            raise ValueError(f"Simulation '{sim_id}' not found.")
        agent = self.db.get_agent(sim_id, agent_id)
        if not agent:
            raise ValueError(f"Agent {agent_id} not found in simulation '{sim_id}'.")

        history = self.db.get_chat_history(sim_id, agent_id)
        memories = "\n".join(f"- {m}" for m in agent.memory) or "- (None)"
        recent_feed = _format_feed(sim.posts, max_posts=20)
        prior_chat = "\n".join(f"{m.role.title()}: {m.content}" for m in history[-8:])

        system_prompt = (
            f"You are {agent.name} ({agent.role}).\n"
            f"Personality: {agent.personality}\n"
            f"Current stance: {agent.stance} (sentiment: {agent.sentiment:+.2f})\n"
            "An interviewer is asking you about what happened in the simulation. "
            "Answer naturally in first person, referencing specific people or events you remember."
        )
        user_message = f"""
Scenario: {sim.topic}

Your Personal Memories:
{memories}

Recent Social Feed:
{recent_feed}

Interview Transcript So Far:
{prior_chat if prior_chat else "(Start of interview)"}

Interviewer asks: {question.strip()}
"""
        answer = await self.llm.generate_text(
            system_prompt,
            user_message,
            api_key=api_key,
            model=model,
            temperature=0.75,
        )
        updated_history = self.db.append_chat_messages(sim_id, agent_id, question.strip(), answer)
        return ChatResponse(
            agent_id=agent.id,
            agent_name=agent.name,
            answer=answer,
            history=updated_history,
        )
