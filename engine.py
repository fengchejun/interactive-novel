import os
import json
from typing import Any, Dict, List, Optional, Tuple

from config import settings
from core_systems.event_bus import EventBus
from core_systems.location_sys import LocationSystem
from core_systems.time_system import advance_time, compute_time_progress
from database.sqlite_db import SQLiteDB
from llm_engine.api_caller import LLMCaller
from llm_engine.prompts import (
    build_summary_prompt,
    build_single_pass_prompt,
)


class InteractiveNovelEngine:
    PLAYER_ID = "role_player"

    def __init__(self) -> None:
        os.makedirs(settings.data_dir, exist_ok=True)
        self.sqlite = SQLiteDB(settings.sqlite_path)
        self.llm = LLMCaller(api_key=settings.llm_api_key, model_name=settings.llm_model_name)
        self.location = LocationSystem()
        self.event_bus = EventBus(self.sqlite)

    def bootstrap_demo_data(self) -> None:
        self._initialize_base_data()
        self._ensure_player_character()

    def _initialize_base_data(self) -> None:
        existing_rules = self.sqlite.get_static_rules()
        if not existing_rules:
            self.sqlite.upsert_static_rule(
                "rules_core",
                "你必须遵循：严禁幻觉、移动需符合地理连通、信息隔离、每回合提供3个选项、输出必须为JSON。",
            )
        existing_base = self.sqlite.get_base_settings()
        if not existing_base:
            self.sqlite.upsert_base_setting(
                "world_core",
                "world",
                "艾尔德拉大陆由王国、学院和遗迹组成。魔法学院重视秩序，旧遗迹潜藏古代符文。",
            )
            self.sqlite.upsert_base_setting(
                "geography_core",
                "geography",
                "主要地点：start_village（起始村庄）、town_square（城镇广场）、forest_edge（森林边缘）、old_ruins（旧遗迹）。",
            )

    def _ensure_player_character(self) -> None:
        if self.sqlite.get_character(self.PLAYER_ID):
            return
        self.sqlite.upsert_character(self.PLAYER_ID, "玩家", "start_village", ["正常"], ["all"])
        self.sqlite.upsert_character("lia", "莉亚", "town_square", ["冷静"], ["all"])

    def start_game(self, name: str, identity: str, initial_location: str, public_background: str, secret: str) -> Dict[str, Any]:
        self._initialize_base_data()
        
        existing_char = self.sqlite.get_character_by_name(name)
        
        if existing_char:
            char_id = str(existing_char["char_id"])
            self.sqlite.set_player_character(char_id)
            
            game_state = self.sqlite.get_game_state()
            char_location = str(existing_char.get("current_location", "start_village"))
            self.sqlite.update_game_state(player_location=char_location)
            
            return {
                "mode": "existing",
                "player_char_id": char_id,
                "player_name": name,
                "current_location": char_location
            }
        
        import re
        char_id = re.sub(r"[^\w\u4e00-\u9fff]", "_", name.strip().lower())
        
        known_info = [public_background, secret] if secret else [public_background]
        self.sqlite.upsert_character(
            char_id=char_id,
            name=name,
            location=initial_location,
            status_tags=[identity],
            known_info=known_info
        )
        
        self.sqlite.set_player_character(char_id)
        self.sqlite.update_game_state(player_location=initial_location)
        
        return {
            "mode": "created",
            "player_char_id": char_id,
            "player_name": name,
            "current_location": initial_location
        }

    def _maybe_compact_history(self) -> None:
        count = self.sqlite.get_turn_count()
        if count < settings.summary_trigger_turns:
            return
        turns = self.sqlite.get_recent_turns(limit=settings.summary_trigger_turns)
        history_text = "\n".join([f"{t.role}: {t.content}" for t in turns])
        prompt = build_summary_prompt(history_text)
        summary = self.llm.summarize_history(prompt)
        state = self.sqlite.get_game_state()
        period = f"M{state['current_month']}-D{state['current_day']}-{state['time_of_day']}"
        self.sqlite.compact_history_to_summary(summary, period)

    def _resolve_action_type(self, user_action: str) -> str:
        if user_action.startswith("/move "):
            return "move"
        return "dialogue"

    def _format_rules_layer(self) -> str:
        rules = self.sqlite.get_static_rules()
        if not rules:
            return "（暂无规则）"
        return "\n\n".join([f"[{r['rule_id']}]\n{r['content']}" for r in rules])

    def _format_base_settings_layer(self) -> str:
        base = self.sqlite.get_base_settings()
        if not base:
            return "（暂无基础设定）"
        # 按类别分组输出，保持“纯文本原封不动”原则：content 不改写，仅加最小标头
        parts: List[str] = []
        for item in base:
            parts.append(f"[{item.get('category','general')}|{item.get('setting_id')}]\n{item.get('content','')}")
        return "\n\n".join(parts)

    def _format_special_settings_layer(self, visible_roles: List[str]) -> str:
        rows = self.sqlite.get_special_settings_for_roles(visible_roles)
        if not rows:
            return "（暂无可见特殊设定）"
        return "\n\n".join([f"[{r.get('category','special')}|{r.get('setting_id')}]\n{r.get('content','')}" for r in rows])

    def _format_recap_layer(self) -> str:
        recent_turns = self.sqlite.get_recent_turns(limit=10)
        summaries = self.sqlite.get_summaries(limit=50)
        summary_text = "\n".join([f"- {s}" for s in summaries]) if summaries else "暂无历史摘要"
        dialogue_text = "\n".join([f"{t.role}: {t.content}" for t in recent_turns]) if recent_turns else "暂无最近对话"
        return f"[久远剧情总结]\n{summary_text}\n\n[最近10轮对话]\n{dialogue_text}".strip()

    def _get_present_npcs(self, game_state: Dict[str, Any]) -> List[Dict[str, Any]]:
        player_location = str(game_state.get("player_location", ""))
        time_of_day = str(game_state.get("time_of_day", "morning"))
        current_turn = self.sqlite.get_turn_count()
        player_char_id = self.sqlite.get_player_character_id()
        present: List[Dict[str, Any]] = []
        for c in self.sqlite.get_characters(limit=200):
            cid = str(c.get("char_id", ""))
            if not cid or cid == player_char_id:
                continue
            npc_loc = self.sqlite.get_npc_location(cid, time_of_day=time_of_day, current_turn=current_turn)
            if not npc_loc:
                npc_loc = str(c.get("current_location", "") or "")
            if npc_loc == player_location:
                present.append(dict(c))
        return present

    def _format_state_layer(self, game_state: Dict[str, Any], present_npcs: List[Dict[str, Any]]) -> str:
        player_char_id = self.sqlite.get_player_character_id()
        player = self.sqlite.get_character(player_char_id) or {}
        player_tags = json.loads(str(player.get("status_tags", "[]") or "[]"))
        public_ids = set(self.sqlite.get_public_special_setting_ids())
        npc_lines: List[str] = []
        for npc in present_npcs:
            npc_id = str(npc.get("char_id", ""))
            npc_name = str(npc.get("name", npc_id))
            npc_tags = json.loads(str(npc.get("status_tags", "[]") or "[]"))
            known_ids = set(self.sqlite.get_special_setting_ids_for_role(npc_id)) | public_ids
            npc_lines.append(
                f"- NPC[{npc_id}|{npc_name}] status_tags={npc_tags} known_special_setting_ids={sorted(list(known_ids))}"
            )
        npc_text = "\n".join(npc_lines) if npc_lines else "（当前场景无NPC）"

        events = self.sqlite.get_event_definitions(limit=10)
        event_text = "\n".join([f"- {e.get('event_id')}({e.get('event_type')})" for e in events]) if events else "（暂无事件定义）"

        return (
            f"[时间地点]\n"
            f"month={game_state.get('current_month')} day={game_state.get('current_day')} time_of_day={game_state.get('time_of_day')}\n"
            f"player_location={game_state.get('player_location')}\n\n"
            f"[玩家]\n"
            f"player_id={player_char_id} status_tags={player_tags}\n\n"
            f"[当前场景NPC]\n{npc_text}\n\n"
            f"[事件]\n{event_text}"
        ).strip()

    @staticmethod
    def _ensure_choices(choices: object) -> List[str]:
        if not isinstance(choices, list):
            return ["继续观察", "主动交涉", "保持现状"]
        normalized = [str(x).strip() for x in choices if str(x).strip()]
        while len(normalized) < 3:
            normalized.append(["继续观察", "主动交涉", "保持现状"][len(normalized)])
        return normalized[:3]

    def _validate_location_delta(self, current_location: str, suggested: str) -> Tuple[str, str]:
        suggested = str(suggested or "").strip()
        if not suggested:
            return "", ""
        if self.location.can_move(current_location, suggested):
            return suggested, ""
        return "", f"非法移动：{current_location} -> {suggested} 不连通"

    def _apply_state_delta(self, state_delta: Dict[str, Any], present_role_ids: List[str]) -> None:
        # 1) 角色状态变更
        for ch in state_delta.get("changed_characters", []) or []:
            if not isinstance(ch, dict):
                continue
            char_id = str(ch.get("char_id", "")).strip()
            if not char_id:
                continue
            existing = self.sqlite.get_character(char_id)
            if not existing:
                continue
            status_tags = json.loads(str(existing.get("status_tags", "[]") or "[]"))
            add_tags = [str(t).strip() for t in (ch.get("status_tags_add", []) or []) if str(t).strip()]
            remove_tags = [str(t).strip() for t in (ch.get("status_tags_remove", []) or []) if str(t).strip()]
            next_tags = [t for t in status_tags if t not in remove_tags]
            for t in add_tags:
                if t not in next_tags:
                    next_tags.append(t)
            loc_override = str(ch.get("location_override", "") or "").strip()
            next_loc = loc_override or str(existing.get("current_location", "") or "")
            self.sqlite.upsert_character(
                char_id=str(existing.get("char_id")),
                name=str(existing.get("name")),
                location=next_loc,
                status_tags=next_tags,
                known_info=json.loads(str(existing.get("known_info", "[]") or "[]")),
            )
            # 关系更新（对玩家/目标的亲密度）
            for rel in ch.get("relationship_updates", []) or []:
                if not isinstance(rel, dict):
                    continue
                target_id = str(rel.get("target_char_id", "")).strip()
                if not target_id:
                    continue
                affinity_delta = int(rel.get("affinity_delta", 0) or 0)
                desc_append = str(rel.get("desc_append", "") or "")
                self.sqlite.apply_relationship_delta(char_id, target_id, affinity_delta, desc_append=desc_append)

        # 2) 解锁特殊设定（写入权限表）
        for unlock in state_delta.get("unlocked_settings", []) or []:
            if not isinstance(unlock, dict):
                continue
            setting_id = str(unlock.get("setting_id", "")).strip()
            if not setting_id or not self.sqlite.special_setting_exists(setting_id):
                continue
            role_ids = [str(r).strip() for r in (unlock.get("role_ids", []) or []) if str(r).strip()]
            # 仅允许写入“在场角色集合”（玩家+同场NPC），避免模型越权写库
            safe_role_ids = [r for r in role_ids if r in present_role_ids]
            if safe_role_ids:
                self.sqlite.grant_setting_access_many(setting_id, safe_role_ids)

    def process_turn(self, user_action: str, manual_time_advance: int = 0) -> Dict[str, Any]:
        self.bootstrap_demo_data()
        game_state = self.sqlite.get_game_state()
        action_type = self._resolve_action_type(user_action)
        action_payload = user_action

        if action_type == "move":
            target = user_action.replace("/move ", "", 1).strip()
            can_move = self.location.can_move(game_state["player_location"], target)
            if not can_move:
                target = self.location.fallback_location(game_state["player_location"])
                action_payload = f"尝试移动失败，改为前往 {target}"
            game_state["player_location"] = target

        present_npcs = self._get_present_npcs(game_state)
        player_char_id = self.sqlite.get_player_character_id()
        visible_roles = [player_char_id] + [str(n.get("char_id", "")) for n in present_npcs if str(n.get("char_id", ""))]

        rules_layer = self._format_rules_layer()
        base_settings_layer = self._format_base_settings_layer()
        special_settings_layer = self._format_special_settings_layer(visible_roles)
        recap_layer = self._format_recap_layer()
        state_layer = self._format_state_layer(game_state, present_npcs)
        user_layer = f"玩家行动：{action_payload}"

        prompt = build_single_pass_prompt(
            rules_layer=rules_layer,
            base_settings_layer=base_settings_layer,
            special_settings_layer=special_settings_layer,
            recap_layer=recap_layer,
            state_layer=state_layer,
            user_layer=user_layer,
        )
        model_resp = self.llm.call_single_pass(prompt, action_payload)
        final_story = str(model_resp.get("final_story", "") or "")
        choices = self._ensure_choices(model_resp.get("choices", []))

        # 地点变化：move 指令优先由后端裁决；对话回合允许模型建议，但必须可达
        location_delta = model_resp.get("location_delta", {}) if isinstance(model_resp.get("location_delta", {}), dict) else {}
        suggested_loc = str(location_delta.get("new_location", "") or "")
        loc_reason = str(location_delta.get("reason", "") or "")
        if action_type != "move":
            new_loc, loc_err = self._validate_location_delta(str(game_state["player_location"]), suggested_loc)
            if loc_err:
                loc_reason = (loc_reason + ("；" if loc_reason else "") + loc_err).strip()
            if new_loc:
                game_state["player_location"] = new_loc

        # 时间推进：仍以“后端规则”为准（3次对话或1次移动推进），模型 reason 仅作解释
        progress = compute_time_progress(
            action_type=action_type,
            dialogue_actions_since_time_advance=int(game_state["dialogue_actions_since_time_advance"]),
            manual_advance=manual_time_advance,
        )
        time_delta = model_resp.get("time_delta", {}) if isinstance(model_resp.get("time_delta", {}), dict) else {}
        time_reason = str(time_delta.get("reason", "") or "")

        time_result = advance_time(
            month=int(game_state["current_month"]),
            day=int(game_state["current_day"]),
            time_of_day=str(game_state["time_of_day"]),
            steps=int(progress["advance_segments"]),
        )

        # 应用状态变化（受限写库）
        state_delta = model_resp.get("state_delta", {}) if isinstance(model_resp.get("state_delta", {}), dict) else {}
        self._apply_state_delta(state_delta, present_role_ids=visible_roles)

        self.sqlite.save_turn("user", user_action, action_type)
        self.sqlite.save_turn("assistant", final_story, "narration")
        self.sqlite.update_game_state(
            current_month=time_result["month"],
            current_day=time_result["day"],
            time_of_day=time_result["time_of_day"],
            player_location=game_state["player_location"],
            dialogue_actions_since_time_advance=progress["new_dialogue_counter"],
        )

        new_state = self.sqlite.get_game_state()
        fired_events = self.event_bus.evaluate_and_trigger(new_state)
        self._maybe_compact_history()

        return {
            "final_story": final_story,
            "choices": choices,
            "game_state": new_state,
            "fired_events": fired_events,
            "llm_mode": {
                "single_pass": self.llm.single_pass_mode,
                "last_error": self.llm.last_error,
            },
            "debug": {
                "time_rule_advance_segments": int(progress["advance_segments"]),
                "time_reason": time_reason,
                "location_reason": loc_reason,
                "present_npcs": [str(n.get("char_id", "")) for n in present_npcs],
                "visible_roles": visible_roles,
            },
        }

    def stream_turn(self, user_action: str, manual_time_advance: int = 0):
        result = self.process_turn(user_action=user_action, manual_time_advance=manual_time_advance)
        for chunk in self.llm.stream_text(result["final_story"]):
            yield chunk
        yield "\n[CHOICES] " + " | ".join(result["choices"])
