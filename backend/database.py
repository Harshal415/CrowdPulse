"""SQLite persistence layer for CrowdPulse simulations, agents, feeds, and graph edges."""

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from backend.config import settings
from backend.schemas import (
    Agent,
    ChatMessage,
    GeneratedAgentSchema,
    InteractionEdge,
    Post,
    SentimentPoint,
    SimulationDetail,
    SimulationSummary,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Lightweight SQLite repository with foreign-key enforcement and WAL mode."""

    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else settings.database_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS simulations (
                    id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    current_round INTEGER NOT NULL DEFAULT 0,
                    report TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    simulation_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    personality TEXT NOT NULL,
                    stance TEXT NOT NULL,
                    sentiment REAL NOT NULL DEFAULT 0.0,
                    memory_json TEXT NOT NULL DEFAULT '[]',
                    FOREIGN KEY (simulation_id) REFERENCES simulations(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    simulation_id TEXT NOT NULL,
                    round_num INTEGER NOT NULL,
                    author_id INTEGER,
                    author_name TEXT NOT NULL,
                    author_role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sentiment REAL NOT NULL DEFAULT 0.0,
                    is_event INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (simulation_id) REFERENCES simulations(id) ON DELETE CASCADE,
                    FOREIGN KEY (author_id) REFERENCES agents(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS edges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    simulation_id TEXT NOT NULL,
                    round_num INTEGER NOT NULL,
                    source_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    relation TEXT NOT NULL,
                    FOREIGN KEY (simulation_id) REFERENCES simulations(id) ON DELETE CASCADE,
                    FOREIGN KEY (source_id) REFERENCES agents(id) ON DELETE CASCADE,
                    FOREIGN KEY (target_id) REFERENCES agents(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS sentiment_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    simulation_id TEXT NOT NULL,
                    round_num INTEGER NOT NULL,
                    avg_sentiment REAL NOT NULL,
                    FOREIGN KEY (simulation_id) REFERENCES simulations(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS chats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    simulation_id TEXT NOT NULL,
                    agent_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (simulation_id) REFERENCES simulations(id) ON DELETE CASCADE,
                    FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agents_sim ON agents(simulation_id);
                CREATE INDEX IF NOT EXISTS idx_posts_sim ON posts(simulation_id);
                CREATE INDEX IF NOT EXISTS idx_edges_sim ON edges(simulation_id);
                CREATE INDEX IF NOT EXISTS idx_chats_sim_agent ON chats(simulation_id, agent_id);
                """
            )

    def create_simulation(
        self,
        topic: str,
        generated_agents: list[GeneratedAgentSchema],
    ) -> SimulationDetail:
        sim_id = uuid.uuid4().hex[:10]
        now = _utc_now()

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO simulations (id, topic, current_round, report, created_at) VALUES (?, ?, 0, '', ?)",
                (sim_id, topic, now),
            )

            sentiments: list[float] = []
            for item in generated_agents:
                score = max(-1.0, min(1.0, float(item.sentiment)))
                sentiments.append(score)
                initial_memory = [item.initial_thought.strip()] if item.initial_thought.strip() else []
                conn.execute(
                    """
                    INSERT INTO agents (simulation_id, name, role, personality, stance, sentiment, memory_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sim_id,
                        item.name.strip(),
                        item.role.strip(),
                        item.personality.strip(),
                        item.stance.strip(),
                        score,
                        json.dumps(initial_memory, ensure_ascii=False),
                    ),
                )

            # Seed Round 0 breaking event with the initial scenario
            conn.execute(
                """
                INSERT INTO posts (simulation_id, round_num, author_id, author_name, author_role, content, sentiment, is_event, created_at)
                VALUES (?, 0, NULL, 'SCENARIO LAUNCH', 'World Event', ?, 0.0, 1, ?)
                """,
                (sim_id, topic, now),
            )

            avg_score = round(sum(sentiments) / len(sentiments), 3) if sentiments else 0.0
            conn.execute(
                "INSERT INTO sentiment_history (simulation_id, round_num, avg_sentiment) VALUES (?, 0, ?)",
                (sim_id, avg_score),
            )

        detail = self.get_simulation(sim_id)
        assert detail is not None
        return detail

    def list_simulations(self) -> list[SimulationSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    s.id,
                    s.topic,
                    s.current_round,
                    s.created_at,
                    (SELECT COUNT(*) FROM agents a WHERE a.simulation_id = s.id) AS agent_count,
                    (SELECT COUNT(*) FROM posts p WHERE p.simulation_id = s.id) AS post_count,
                    COALESCE((SELECT AVG(a.sentiment) FROM agents a WHERE a.simulation_id = s.id), 0.0) AS avg_sentiment
                FROM simulations s
                ORDER BY s.created_at DESC
                """
            ).fetchall()

        return [
            SimulationSummary(
                id=row["id"],
                topic=row["topic"],
                current_round=row["current_round"],
                agent_count=row["agent_count"],
                post_count=row["post_count"],
                avg_sentiment=round(float(row["avg_sentiment"]), 3),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def get_simulation(self, sim_id: str) -> SimulationDetail | None:
        with self._connect() as conn:
            sim_row = conn.execute("SELECT * FROM simulations WHERE id = ?", (sim_id,)).fetchone()
            if not sim_row:
                return None

            agent_rows = conn.execute(
                "SELECT * FROM agents WHERE simulation_id = ? ORDER BY id ASC", (sim_id,)
            ).fetchall()
            post_rows = conn.execute(
                "SELECT * FROM posts WHERE simulation_id = ? ORDER BY id ASC", (sim_id,)
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT * FROM edges WHERE simulation_id = ? ORDER BY id ASC", (sim_id,)
            ).fetchall()
            sent_rows = conn.execute(
                "SELECT round_num, avg_sentiment FROM sentiment_history WHERE simulation_id = ? ORDER BY id ASC",
                (sim_id,),
            ).fetchall()

        agents = [
            Agent(
                id=r["id"],
                simulation_id=r["simulation_id"],
                name=r["name"],
                role=r["role"],
                personality=r["personality"],
                stance=r["stance"],
                sentiment=float(r["sentiment"]),
                memory=json.loads(r["memory_json"] or "[]"),
            )
            for r in agent_rows
        ]
        posts = [
            Post(
                id=r["id"],
                simulation_id=r["simulation_id"],
                round_num=r["round_num"],
                author_id=r["author_id"],
                author_name=r["author_name"],
                author_role=r["author_role"],
                content=r["content"],
                sentiment=float(r["sentiment"]),
                is_event=bool(r["is_event"]),
                created_at=r["created_at"],
            )
            for r in post_rows
        ]
        edges = [
            InteractionEdge(
                id=r["id"],
                simulation_id=r["simulation_id"],
                round_num=r["round_num"],
                source_id=r["source_id"],
                target_id=r["target_id"],
                relation=r["relation"],
            )
            for r in edge_rows
        ]
        sentiment_history = [
            SentimentPoint(round_num=r["round_num"], avg_sentiment=float(r["avg_sentiment"]))
            for r in sent_rows
        ]

        return SimulationDetail(
            id=sim_row["id"],
            topic=sim_row["topic"],
            current_round=sim_row["current_round"],
            report=sim_row["report"],
            created_at=sim_row["created_at"],
            agents=agents,
            posts=posts,
            edges=edges,
            sentiment_history=sentiment_history,
        )

    def delete_simulation(self, sim_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM simulations WHERE id = ?", (sim_id,))
            return cur.rowcount > 0

    def get_agent(self, sim_id: str, agent_id: int) -> Agent | None:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM agents WHERE simulation_id = ? AND id = ?", (sim_id, agent_id)
            ).fetchone()
        if not r:
            return None
        return Agent(
            id=r["id"],
            simulation_id=r["simulation_id"],
            name=r["name"],
            role=r["role"],
            personality=r["personality"],
            stance=r["stance"],
            sentiment=float(r["sentiment"]),
            memory=json.loads(r["memory_json"] or "[]"),
        )

    def add_post(
        self,
        sim_id: str,
        round_num: int,
        author_id: int | None,
        author_name: str,
        author_role: str,
        content: str,
        sentiment: float = 0.0,
        is_event: bool = False,
    ) -> Post:
        now = _utc_now()
        score = max(-1.0, min(1.0, float(sentiment)))
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO posts (simulation_id, round_num, author_id, author_name, author_role, content, sentiment, is_event, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sim_id, round_num, author_id, author_name, author_role, content, score, int(is_event), now),
            )
            post_id = cur.lastrowid

        assert post_id is not None
        return Post(
            id=post_id,
            simulation_id=sim_id,
            round_num=round_num,
            author_id=author_id,
            author_name=author_name,
            author_role=author_role,
            content=content,
            sentiment=score,
            is_event=is_event,
            created_at=now,
        )

    def update_agent_state(self, agent_id: int, stance: str, sentiment: float, memory: list[str]) -> None:
        score = max(-1.0, min(1.0, float(sentiment)))
        with self._connect() as conn:
            conn.execute(
                "UPDATE agents SET stance = ?, sentiment = ?, memory_json = ? WHERE id = ?",
                (stance, score, json.dumps(memory, ensure_ascii=False), agent_id),
            )

    def add_edge(
        self,
        sim_id: str,
        round_num: int,
        source_id: int,
        target_id: int,
        relation: str,
    ) -> InteractionEdge:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO edges (simulation_id, round_num, source_id, target_id, relation)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sim_id, round_num, source_id, target_id, relation),
            )
            edge_id = cur.lastrowid

        assert edge_id is not None
        return InteractionEdge(
            id=edge_id,
            simulation_id=sim_id,
            round_num=round_num,
            source_id=source_id,
            target_id=target_id,
            relation=relation,  # type: ignore[arg-type]
        )

    def record_round_completion(self, sim_id: str, round_num: int, avg_sentiment: float) -> SentimentPoint:
        avg_score = round(float(avg_sentiment), 3)
        with self._connect() as conn:
            conn.execute("UPDATE simulations SET current_round = ? WHERE id = ?", (round_num, sim_id))
            conn.execute(
                "INSERT INTO sentiment_history (simulation_id, round_num, avg_sentiment) VALUES (?, ?, ?)",
                (sim_id, round_num, avg_score),
            )
        return SentimentPoint(round_num=round_num, avg_sentiment=avg_score)

    def save_report(self, sim_id: str, report: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE simulations SET report = ? WHERE id = ?", (report, sim_id))

    def get_chat_history(self, sim_id: str, agent_id: int) -> list[ChatMessage]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM chats WHERE simulation_id = ? AND agent_id = ? ORDER BY id ASC",
                (sim_id, agent_id),
            ).fetchall()
        return [ChatMessage(role=r["role"], content=r["content"]) for r in rows]

    def append_chat_messages(
        self, sim_id: str, agent_id: int, user_question: str, assistant_answer: str
    ) -> list[ChatMessage]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO chats (simulation_id, agent_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
                (sim_id, agent_id, user_question, now),
            )
            conn.execute(
                "INSERT INTO chats (simulation_id, agent_id, role, content, created_at) VALUES (?, ?, 'assistant', ?, ?)",
                (sim_id, agent_id, assistant_answer, now),
            )
        return self.get_chat_history(sim_id, agent_id)
