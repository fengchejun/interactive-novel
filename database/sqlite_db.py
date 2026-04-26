import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple


@dataclass
class TurnRecord:
    role: str
    content: str
    action_type: str


class SQLiteDB:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterable[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS Game_State (
                    save_id INTEGER PRIMARY KEY,
                    current_month INTEGER NOT NULL DEFAULT 1,
                    current_day INTEGER NOT NULL DEFAULT 1,
                    time_of_day TEXT NOT NULL DEFAULT 'morning',
                    player_location TEXT NOT NULL DEFAULT 'start_village',
                    dialogue_actions_since_time_advance INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS Characters (
                    char_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    current_location TEXT,
                    status_tags TEXT NOT NULL DEFAULT '[]',
                    known_info TEXT NOT NULL DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS Relationships (
                    char_a_id TEXT NOT NULL,
                    char_b_id TEXT NOT NULL,
                    affinity_score INTEGER NOT NULL DEFAULT 0,
                    relationship_desc TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (char_a_id, char_b_id)
                );

                CREATE TABLE IF NOT EXISTS Chat_History (
                    turn_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS Story_Summary (
                    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    time_period TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS NPC_Schedule (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    npc_id TEXT NOT NULL,
                    time_of_day TEXT NOT NULL,
                    location_id TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS Active_Events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL,
                    npc_id TEXT NOT NULL,
                    override_location_id TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 100,
                    expires_at_turn INTEGER
                );

                CREATE TABLE IF NOT EXISTS Events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    trigger_rule_json TEXT NOT NULL,
                    effect_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS Event_Log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO Game_State
                (save_id, current_month, current_day, time_of_day, player_location, dialogue_actions_since_time_advance)
                VALUES (1, 1, 1, 'morning', 'start_village', 0)
                """
            )

    def upsert_character(self, char_id: str, name: str, location: str, status_tags: List[str], known_info: List[str]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Characters (char_id, name, current_location, status_tags, known_info)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(char_id) DO UPDATE SET
                    name=excluded.name,
                    current_location=excluded.current_location,
                    status_tags=excluded.status_tags,
                    known_info=excluded.known_info
                """,
                (char_id, name, location, json.dumps(status_tags, ensure_ascii=False), json.dumps(known_info, ensure_ascii=False)),
            )

    def save_turn(self, role: str, content: str, action_type: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO Chat_History (role, content, action_type) VALUES (?, ?, ?)",
                (role, content, action_type),
            )

    def get_recent_turns(self, limit: int) -> List[TurnRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT role, content, action_type FROM Chat_History ORDER BY turn_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        rows = list(reversed(rows))
        return [TurnRecord(role=r["role"], content=r["content"], action_type=r["action_type"]) for r in rows]

    def get_turn_count(self) -> int:
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM Chat_History").fetchone()
        return int(row["c"])

    def compact_history_to_summary(self, summary_text: str, period_label: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO Story_Summary (time_period, summary_text) VALUES (?, ?)",
                (period_label, summary_text),
            )
            conn.execute("DELETE FROM Chat_History")

    def get_summaries(self, limit: int = 10) -> List[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT summary_text FROM Story_Summary ORDER BY chunk_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [r["summary_text"] for r in reversed(rows)]

    def get_game_state(self) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM Game_State WHERE save_id = 1").fetchone()
        return dict(row) if row else {}

    def update_game_state(self, **updates: Any) -> None:
        if not updates:
            return
        keys = list(updates.keys())
        set_clause = ", ".join([f"{k} = ?" for k in keys])
        values = [updates[k] for k in keys]
        values.append(1)
        with self._conn() as conn:
            conn.execute(f"UPDATE Game_State SET {set_clause} WHERE save_id = ?", values)

    def set_relationship(self, char_a_id: str, char_b_id: str, affinity_score: int, relationship_desc: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Relationships (char_a_id, char_b_id, affinity_score, relationship_desc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(char_a_id, char_b_id) DO UPDATE SET
                    affinity_score=excluded.affinity_score,
                    relationship_desc=excluded.relationship_desc
                """,
                (char_a_id, char_b_id, affinity_score, relationship_desc),
            )

    def get_visible_character_info(self, viewer_ids: List[str]) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM Characters").fetchall()
        result: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            known_info = json.loads(item["known_info"] or "[]")
            if "all" in known_info or any(v in known_info for v in viewer_ids):
                result.append(item)
        return result

    def get_npc_location(self, npc_id: str, time_of_day: str, current_turn: int) -> Optional[str]:
        with self._conn() as conn:
            active = conn.execute(
                """
                SELECT override_location_id FROM Active_Events
                WHERE npc_id = ?
                  AND (expires_at_turn IS NULL OR expires_at_turn >= ?)
                ORDER BY priority DESC, id DESC
                LIMIT 1
                """,
                (npc_id, current_turn),
            ).fetchone()
            if active:
                return str(active["override_location_id"])
            base = conn.execute(
                """
                SELECT location_id FROM NPC_Schedule
                WHERE npc_id = ? AND time_of_day = ?
                ORDER BY id DESC LIMIT 1
                """,
                (npc_id, time_of_day),
            ).fetchone()
            return str(base["location_id"]) if base else None

    def get_enabled_events(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM Events WHERE enabled = 1").fetchall()
        return [dict(r) for r in rows]

    def log_event(self, event_id: str, payload: Dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO Event_Log (event_id, payload_json) VALUES (?, ?)",
                (event_id, json.dumps(payload, ensure_ascii=False)),
            )
