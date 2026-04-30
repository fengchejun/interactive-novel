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
                    dialogue_actions_since_time_advance INTEGER NOT NULL DEFAULT 0,
                    player_char_id TEXT NOT NULL DEFAULT 'role_player',
                    current_turn INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS Locations (
                    location_id TEXT PRIMARY KEY,
                    location_name TEXT NOT NULL,
                    description TEXT
                );

                CREATE TABLE IF NOT EXISTS Characters (
                    char_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    current_location TEXT,
                    status_tags TEXT NOT NULL DEFAULT '[]',
                    known_info TEXT NOT NULL DEFAULT '[]',
                    current_behavior TEXT NOT NULL DEFAULT 'schedule'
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
                    char_id TEXT,
                    time_of_day TEXT NOT NULL,
                    start_turn_mod INTEGER DEFAULT 0,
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

                CREATE TABLE IF NOT EXISTS Character_Info (
                    info_id TEXT PRIMARY KEY,
                    char_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    known_by TEXT NOT NULL DEFAULT '["all"]',
                    is_secret INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS Event_Log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );

                -- 第一层：基础规则（静态文本）
                CREATE TABLE IF NOT EXISTS Static_Rules (
                    rule_id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );

                -- 第二层：基础设定（静态文本，全员可见）
                CREATE TABLE IF NOT EXISTS Base_Settings (
                    setting_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );

                -- 第三层：特殊设定（半静态文本，按权限/公开控制）
                CREATE TABLE IF NOT EXISTS Special_Settings (
                    setting_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    is_public INTEGER NOT NULL DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );

                -- 第三层：知晓权限（多对多）
                CREATE TABLE IF NOT EXISTS Setting_Access (
                    setting_id TEXT NOT NULL,
                    role_id TEXT NOT NULL,
                    PRIMARY KEY (setting_id, role_id)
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

    # ========= 第一层：规则层 =========
    def upsert_static_rule(self, rule_id: str, content: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Static_Rules (rule_id, content, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(rule_id) DO UPDATE SET
                    content=excluded.content,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (rule_id, content),
            )

    def get_static_rules(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT rule_id, content, updated_at FROM Static_Rules ORDER BY rule_id"
            ).fetchall()
        return [dict(r) for r in rows]

    # ========= 第二层：基础设定层 =========
    def upsert_base_setting(self, setting_id: str, category: str, content: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Base_Settings (setting_id, category, content, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(setting_id) DO UPDATE SET
                    category=excluded.category,
                    content=excluded.content,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (setting_id, category, content),
            )

    def get_base_settings(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            if category:
                rows = conn.execute(
                    "SELECT setting_id, category, content, updated_at FROM Base_Settings WHERE category = ? ORDER BY setting_id",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT setting_id, category, content, updated_at FROM Base_Settings ORDER BY setting_id"
                ).fetchall()
        return [dict(r) for r in rows]

    # ========= 第三层：特殊设定层 =========
    def upsert_special_setting(self, setting_id: str, category: str, content: str, is_public: bool = False) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Special_Settings (setting_id, category, content, is_public, created_at, updated_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(setting_id) DO UPDATE SET
                    category=excluded.category,
                    content=excluded.content,
                    is_public=excluded.is_public,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (setting_id, category, content, 1 if is_public else 0),
            )

    def set_special_setting_public(self, setting_id: str, is_public: bool) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE Special_Settings SET is_public = ?, updated_at = CURRENT_TIMESTAMP WHERE setting_id = ?",
                (1 if is_public else 0, setting_id),
            )

    def special_setting_exists(self, setting_id: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 AS ok FROM Special_Settings WHERE setting_id = ? LIMIT 1",
                (setting_id,),
            ).fetchone()
        return bool(row)

    def grant_setting_access(self, setting_id: str, role_id: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO Setting_Access (setting_id, role_id) VALUES (?, ?)",
                (setting_id, role_id),
            )

    def grant_setting_access_many(self, setting_id: str, role_ids: List[str]) -> None:
        if not role_ids:
            return
        with self._conn() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO Setting_Access (setting_id, role_id) VALUES (?, ?)",
                [(setting_id, rid) for rid in role_ids],
            )

    def get_special_setting_ids_for_role(self, role_id: str) -> List[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT setting_id FROM Setting_Access WHERE role_id = ? ORDER BY setting_id",
                (role_id,),
            ).fetchall()
        return [str(r["setting_id"]) for r in rows]

    def get_public_special_setting_ids(self) -> List[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT setting_id FROM Special_Settings WHERE is_public = 1 ORDER BY setting_id"
            ).fetchall()
        return [str(r["setting_id"]) for r in rows]

    def get_special_settings_for_roles(self, role_ids: List[str]) -> List[Dict[str, Any]]:
        # 返回已公开的设定 + 指定角色集合可见的设定（去重）
        role_ids = [str(r) for r in role_ids if str(r).strip()]
        with self._conn() as conn:
            if role_ids:
                placeholders = ",".join(["?"] * len(role_ids))
                rows = conn.execute(
                    f"""
                    SELECT DISTINCT s.setting_id, s.category, s.content, s.is_public
                    FROM Special_Settings s
                    LEFT JOIN Setting_Access a ON a.setting_id = s.setting_id
                    WHERE s.is_public = 1 OR a.role_id IN ({placeholders})
                    ORDER BY s.setting_id
                    """,
                    tuple(role_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT setting_id, category, content, is_public
                    FROM Special_Settings
                    WHERE is_public = 1
                    ORDER BY setting_id
                    """
                ).fetchall()
        return [dict(r) for r in rows]

    def upsert_character(self, char_id: str, name: str, location: str, status_tags: List[str], known_info: List[str], current_behavior: str = 'schedule') -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Characters (char_id, name, current_location, status_tags, known_info, current_behavior)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(char_id) DO UPDATE SET
                    name=excluded.name,
                    current_location=excluded.current_location,
                    status_tags=excluded.status_tags,
                    known_info=excluded.known_info,
                    current_behavior=excluded.current_behavior
                """,
                (char_id, name, location, json.dumps(status_tags, ensure_ascii=False), json.dumps(known_info, ensure_ascii=False), current_behavior),
            )

    def get_character(self, char_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT char_id, name, current_location, status_tags, known_info FROM Characters WHERE char_id = ? LIMIT 1",
                (char_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_character_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        normalized_name = str(name).strip()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT char_id, name, current_location, status_tags, known_info, current_behavior FROM Characters WHERE TRIM(name) = ? LIMIT 1",
                (normalized_name,),
            ).fetchone()
        return dict(row) if row else None

    def get_characters_at_location(self, location_id: str) -> List[str]:
        """
        获取指定地点的所有角色ID（用于防瞬移约束）
        """
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT char_id FROM Characters WHERE current_location = ?",
                (location_id,),
            ).fetchall()
        return [str(r["char_id"]) for r in rows]

    def update_character_behavior(self, char_id: str, behavior: str) -> None:
        """
        更新角色行为状态
        """
        with self._conn() as conn:
            conn.execute(
                "UPDATE Characters SET current_behavior = ? WHERE char_id = ?",
                (behavior, char_id),
            )

    def update_character_location(self, char_id: str, location_id: str) -> None:
        """
        更新角色位置
        """
        with self._conn() as conn:
            conn.execute(
                "UPDATE Characters SET current_location = ? WHERE char_id = ?",
                (location_id, char_id),
            )

    def get_characters_with_behavior(self, behavior: str) -> List[Dict[str, Any]]:
        """
        获取具有指定行为状态的角色
        """
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT char_id, name, current_location, status_tags, known_info FROM Characters WHERE current_behavior = ?",
                (behavior,),
            ).fetchall()
        return [dict(r) for r in rows]

    def location_exists(self, location_id: str) -> bool:
        """
        检查地点是否存在于数据库中
        """
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM Locations WHERE location_id = ?",
                (location_id,),
            ).fetchone()
        return row is not None

    def upsert_location(self, location_id: str, location_name: str, description: str = "") -> None:
        """
        插入或更新地点
        """
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO Locations (location_id, location_name, description)
                VALUES (?, ?, ?)
                """,
                (location_id, location_name, description),
            )

    def get_all_locations(self) -> List[Dict[str, Any]]:
        """
        获取所有地点
        """
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT location_id, location_name, description FROM Locations"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_npc_schedule(self, char_id: str, current_turn: int) -> Optional[str]:
        """
        获取NPC在当前时间刻的目标地点（按回合数）
        """
        with self._conn() as conn:
            # 优先使用新字段，兼容旧字段
            row = conn.execute(
                """
                SELECT location_id FROM NPC_Schedule 
                WHERE (char_id = ? OR npc_id = ?) 
                  AND start_turn_mod <= ? 
                ORDER BY start_turn_mod DESC 
                LIMIT 1
                """,
                (char_id, char_id, current_turn),
            ).fetchone()
        return str(row["location_id"]) if row else None

    def get_npc_schedule_location(self, char_id: str, time_of_day: str) -> Optional[str]:
        """
        获取NPC在指定时间段的目标地点（按 time_of_day）
        """
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT location_id FROM NPC_Schedule 
                WHERE (char_id = ? OR npc_id = ?) 
                  AND time_of_day = ?
                ORDER BY id DESC 
                LIMIT 1
                """,
                (char_id, char_id, time_of_day),
            ).fetchone()
        return str(row["location_id"]) if row else None

    def upsert_npc_schedule(self, char_id: str, time_of_day: str, location_id: str) -> None:
        """
        插入或更新 NPC 日程安排
        """
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO NPC_Schedule (char_id, npc_id, time_of_day, location_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(char_id, time_of_day) DO UPDATE SET
                    location_id=excluded.location_id
                """,
                (char_id, char_id, time_of_day, location_id),
            )

    def clear_npc_schedule(self) -> None:
        """
        清空 NPC 日程表（用于重新导入配置）
        """
        with self._conn() as conn:
            conn.execute("DELETE FROM NPC_Schedule")

    def set_player_character(self, char_id: str) -> None:
        self.update_game_state(player_char_id=char_id)

    def get_player_character_id(self) -> str:
        state = self.get_game_state()
        return str(state.get("player_char_id", "role_player"))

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

    def get_game_state_value(self, key: str, default: Any = None) -> Any:
        state = self.get_game_state()
        return state.get(key, default)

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

    def get_relationship(self, char_a_id: str, char_b_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT char_a_id, char_b_id, affinity_score, relationship_desc
                FROM Relationships
                WHERE char_a_id = ? AND char_b_id = ?
                LIMIT 1
                """,
                (char_a_id, char_b_id),
            ).fetchone()
        return dict(row) if row else None

    def apply_relationship_delta(
        self,
        char_a_id: str,
        char_b_id: str,
        affinity_delta: int,
        desc_append: str = "",
        min_affinity: int = -100,
        max_affinity: int = 100,
    ) -> None:
        current = self.get_relationship(char_a_id, char_b_id) or {
            "affinity_score": 0,
            "relationship_desc": "",
        }
        next_score = int(current.get("affinity_score", 0)) + int(affinity_delta)
        next_score = max(min_affinity, min(max_affinity, next_score))
        old_desc = str(current.get("relationship_desc", "") or "")
        if desc_append:
            next_desc = (old_desc + ("；" if old_desc else "") + str(desc_append)).strip()
        else:
            next_desc = old_desc
        self.set_relationship(char_a_id, char_b_id, next_score, next_desc)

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

    def upsert_character_info(
        self,
        info_id: str,
        char_id: str,
        content: str,
        known_by: List[str],
        is_secret: bool = False,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Character_Info (info_id, char_id, content, known_by, is_secret)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(info_id) DO UPDATE SET
                    char_id=excluded.char_id,
                    content=excluded.content,
                    known_by=excluded.known_by,
                    is_secret=excluded.is_secret
                """,
                (
                    info_id,
                    char_id,
                    content,
                    json.dumps(known_by, ensure_ascii=False),
                    1 if is_secret else 0,
                ),
            )

    def upsert_event_definition(
        self,
        event_id: str,
        event_type: str,
        trigger_rule: Dict[str, Any],
        effect: Dict[str, Any],
        enabled: bool = True,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO Events (event_id, event_type, trigger_rule_json, effect_json, enabled)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    event_type=excluded.event_type,
                    trigger_rule_json=excluded.trigger_rule_json,
                    effect_json=excluded.effect_json,
                    enabled=excluded.enabled
                """,
                (
                    event_id,
                    event_type,
                    json.dumps(trigger_rule, ensure_ascii=False),
                    json.dumps(effect, ensure_ascii=False),
                    1 if enabled else 0,
                ),
            )

    def get_characters(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT char_id, name, current_location, status_tags FROM Characters ORDER BY name LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_character_infos(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT info_id, char_id, content, known_by, is_secret FROM Character_Info ORDER BY info_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_event_definitions(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT event_id, event_type, trigger_rule_json, effect_json FROM Events WHERE enabled = 1 ORDER BY event_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
