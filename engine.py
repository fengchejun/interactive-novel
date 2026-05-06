import os
import json
from pathlib import Path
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
        
        # 从 world_map_desc.txt 提取地点并导入数据库
        self._import_locations_from_desc()

    def _import_locations_from_desc(self) -> None:
        """
        从 world_map_desc.txt 提取所有由英文小括号括住的英文字段作为地点
        只提取英文ID，不提取中文名（AI返回的是纯英文名）
        """
        import re
        
        desc_path = str(Path(settings.project_root) / "data" / "world_map_desc.txt")
        
        if not os.path.exists(desc_path):
            print(f"警告：世界地图描述文件不存在: {desc_path}")
            return
        
        try:
            with open(desc_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # 提取所有由英文小括号括住的英文字段
            # 匹配模式：(location_id) 其中 location_id 只包含小写字母、数字和下划线
            pattern = r'\(([a-z0-9_]+)\)'
            matches = re.findall(pattern, content)
            
            # 去重
            unique_locations = list(set(matches))
            
            # 插入数据库（只使用英文ID作为location_name）
            for loc_id in unique_locations:
                self.sqlite.upsert_location(loc_id, loc_id)
            
            print(f"[OK] 成功从 world_map_desc.txt 导入 {len(unique_locations)} 个地点")
            print(f"     地点列表: {', '.join(sorted(unique_locations))}")
            
        except Exception as e:
            print(f"[ERROR] 导入地点失败: {str(e)}")

    def _ensure_player_character(self) -> None:
        if self.sqlite.get_character(self.PLAYER_ID):
            return
        
        # 使用故事设定中的初始地点：campus_gate（正门及周边）
        self.sqlite.upsert_character(self.PLAYER_ID, "玩家", "campus_gate", ["正常"], ["all"])
        
        # 从 JSON 配置文件导入 NPC 数据
        self._load_npc_configs()

    def _load_npc_configs(self) -> None:
        """
        双 JSON 文件协同初始化 NPC：
        1. 先从角色设定 JSON 加载人物基础数据（姓名、tags等）
        2. 后从 npc_schedules.json 加载日程表数据，并设定初始位置为 morning 的地点
        """
        try:
            # ========== 第一步：加载人物基础数据 ==========
            character_json_path = str(Path(settings.project_root) / "data" / "raw" / "角色设定.json")
            
            if os.path.exists(character_json_path):
                with open(character_json_path, 'r', encoding='utf-8') as f:
                    character_data = json.load(f)
                
                for char_id, char_info in character_data.items():
                    # 只处理 NPC（排除玩家角色）
                    if char_id == self.PLAYER_ID:
                        continue
                    
                    name = str(char_info.get("name", char_id))
                    tags = char_info.get("tags", [])
                    known_info = char_info.get("known_info", ["all"])
                    
                    # 检查角色是否已存在
                    existing_char = self.sqlite.get_character(char_id)
                    
                    if existing_char:
                        # 更新 tags（合并新旧）
                        existing_tags = json.loads(str(existing_char.get("status_tags", "[]")))
                        new_tags = list(set(existing_tags + tags))
                        current_location = str(existing_char.get("current_location", ""))
                        
                        self.sqlite.upsert_character(
                            char_id=char_id,
                            name=name,
                            location=current_location,
                            status_tags=new_tags,
                            known_info=known_info,
                            current_behavior="schedule"
                        )
                    else:
                        # 新建角色，暂不设置位置（后续日程表会设置）
                        self.sqlite.upsert_character(
                            char_id=char_id,
                            name=name,
                            location="",
                            status_tags=tags,
                            known_info=known_info,
                            current_behavior="schedule"
                        )
                
                print(f"✓ 成功从角色设定.json 加载 {len(character_data)} 个人物基础数据")
            else:
                print(f"提示：角色设定文件不存在: {character_json_path}")
            
            # ========== 第二步：加载日程表数据并设定初始位置 ==========
            schedule_json_path = str(Path(settings.project_root) / "data" / "npc_schedules.json")
            
            if not os.path.exists(schedule_json_path):
                print(f"警告：日程配置文件不存在: {schedule_json_path}")
                return
            
            with open(schedule_json_path, 'r', encoding='utf-8') as f:
                schedule_data = json.load(f)
            
            # 清空旧的作息表数据
            self.sqlite.clear_npc_schedule()
            
            for char_id, schedule in schedule_data.items():
                # 插入作息表数据
                for time_of_day, location_id in schedule.items():
                    self.sqlite.upsert_npc_schedule(char_id, time_of_day, location_id)
                
                # 【关键动作】：将 morning 的地点设为初始位置
                initial_location = str(schedule.get("morning", ""))
                if initial_location:
                    self.sqlite.update_character_location(char_id, initial_location)
            
            print(f"✓ 成功从 npc_schedules.json 加载 {len(schedule_data)} 个日程配置")
            print(f"  已将所有 NPC 的初始位置设为 morning 日程地点")
            
        except Exception as e:
            print(f"错误：加载 NPC 配置失败: {e}")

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

    def _load_world_map_desc(self) -> str:
        """
        读取静态空间地图描述文件
        """
        map_path = str(Path(settings.project_root) / "data" / "world_map_desc.txt")
        if not os.path.exists(map_path):
            return "【世界地图】\n- 暂无地图信息"
        try:
            with open(map_path, 'r', encoding='utf-8') as f:
                return f.read().strip()
        except Exception as e:
            return f"【世界地图】\n- 读取失败: {str(e)}"

    def _format_rules_layer(self) -> str:
        rules = self.sqlite.get_static_rules()
        if not rules:
            return "（暂无规则）"
        return "\n\n".join([f"[{r['rule_id']}]\n{r['content']}" for r in rules])

    def _format_base_settings_layer(self) -> str:
        """
        格式化基础设定层，包含静态空间地图注入（统一插入到第二层）
        """
        # 先加载地图信息
        world_map = self._load_world_map_desc()
        
        # 再加载数据库中的基础设定
        base = self.sqlite.get_base_settings()
        if not base:
            return world_map
        
        parts: List[str] = []
        for item in base:
            parts.append(f"[{item.get('category','general')}|{item.get('setting_id')}]\n{item.get('content','')}")
        
        # 将地图信息作为前缀插入第二层
        return f"{world_map}\n\n{'\n\n'.join(parts)}"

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

    def _get_characters_at_location(self, location_id: str) -> List[str]:
        """
        获取指定地点的所有角色ID（动态防瞬移查询）
        """
        return self.sqlite.get_characters_at_location(location_id)

    def _format_state_layer(self, game_state: Dict[str, Any], present_npcs: List[Dict[str, Any]]) -> str:
        player_char_id = self.sqlite.get_player_character_id()
        player_location = str(game_state.get("player_location", ""))
        player = self.sqlite.get_character(player_char_id) or {}
        player_tags = json.loads(str(player.get("status_tags", "[]") or "[]"))
        
        # 获取当前地点的所有角色（用于防瞬移约束）
        present_char_ids = self._get_characters_at_location(player_location)
        present_char_ids_str = ", ".join(present_char_ids) if present_char_ids else "无"
        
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
            f"player_location={player_location}\n\n"
            f"[玩家]\n"
            f"player_id={player_char_id} status_tags={player_tags}\n\n"
            f"[当前场景NPC]\n{npc_text}\n\n"
            f"[事件]\n{event_text}\n\n"
            f"[系统强制约束]\n"
            f"当前你的位置：{player_location}。\n"
            f"当前场景内仅有以下角色存在：{present_char_ids_str}。\n"
            f"绝对禁止虚构不在场角色！如果玩家试图与不在列表中的角色互动，必须指出对方不在这里。"
        ).strip()

    def tick_schedule(self) -> None:
        """
        后台静默调度器：时间推进时自动移动 NPC
        """
        game_state = self.sqlite.get_game_state()
        current_time_of_day = str(game_state.get("time_of_day", "morning"))
        
        # 获取所有受日程表控制的NPC（current_behavior == 'schedule'）
        schedule_npcs = self.sqlite.get_characters_with_behavior("schedule")
        
        for npc in schedule_npcs:
            char_id = str(npc.get("char_id", ""))
            current_loc = str(npc.get("current_location", ""))
            
            # 查询该 NPC 在当前 time_of_day 应该在哪
            target_loc = self.sqlite.get_npc_schedule_location(char_id, current_time_of_day)
            
            # 如果目标地点与当前地点不同，则移动
            if target_loc and target_loc != current_loc:
                status_tags = json.loads(str(npc.get("status_tags", "[]")))
                known_info = json.loads(str(npc.get("known_info", "[]")))
                self.sqlite.upsert_character(
                    char_id=char_id,
                    name=str(npc.get("name")),
                    location=target_loc,
                    status_tags=status_tags,
                    known_info=known_info,
                    current_behavior="schedule"
                )

    def parse_movement_json(self, ai_json: Dict[str, Any], game_state: Dict[str, Any]) -> None:
        """
        前台AI接管解析器：解析大模型返回的JSON代码块
        处理玩家移动和NPC行为覆写
        """
        # 处理玩家移动
        location_delta = ai_json.get("location_delta", {})
        if isinstance(location_delta, dict):
            new_location = str(location_delta.get("new_location", "") or "")
            if new_location:
                # 验证移动是否合法：检查地点是否存在于数据库中
                if self.sqlite.location_exists(new_location):
                    game_state["player_location"] = new_location
                    
                    # 更新跟随玩家的NPC位置
                    following_npcs = self.sqlite.get_characters_with_behavior("following_player")
                    for npc in following_npcs:
                        self.sqlite.update_character_location(str(npc.get("char_id", "")), new_location)
        
        # 处理NPC行为覆写
        behavior_overrides = ai_json.get("npc_behavior_override", [])
        if isinstance(behavior_overrides, list):
            for override in behavior_overrides:
                if not isinstance(override, dict):
                    continue
                role_id = str(override.get("role_id", ""))
                new_behavior = str(override.get("new_behavior", ""))
                new_location = str(override.get("new_location", ""))
                
                if role_id and new_behavior:
                    self.sqlite.update_character_behavior(role_id, new_behavior)
                    if new_location:
                        self.sqlite.update_character_location(role_id, new_location)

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
            # 关闭强制设置NPC位置功能
            # loc_override = str(ch.get("location_override", "") or "").strip()
            # next_loc = loc_override or str(existing.get("current_location", "") or "")
            next_loc = str(existing.get("current_location", "") or "")
            
            # 处理行为覆写
            behavior_override = str(ch.get("behavior_override", "") or "").strip()
            next_behavior = behavior_override or str(existing.get("current_behavior", "schedule"))
            
            self.sqlite.upsert_character(
                char_id=str(existing.get("char_id")),
                name=str(existing.get("name")),
                location=next_loc,
                status_tags=next_tags,
                known_info=json.loads(str(existing.get("known_info", "[]") or "[]")),
                current_behavior=next_behavior,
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

    def process_turn(self, user_action: str, manual_time_advance: int = 0, max_tokens: int = 2048) -> Dict[str, Any]:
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
            max_tokens=max_tokens,
        )
        
        # ====== 日志记录：打印发送给AI的完整提示词 ======
        print("\n" + "="*80)
        print("【发送给 AI 的完整提示词】")
        print("="*80)
        print(prompt)
        print("="*80 + "\n")
        
        model_resp = self.llm.call_single_pass(prompt, action_payload, max_tokens=max_tokens)
        
        # ====== 日志记录：打印AI返回的完整JSON ======
        print("\n" + "="*80)
        print("【AI 返回的完整 JSON 响应】")
        print("="*80)
        print(json.dumps(model_resp, ensure_ascii=False, indent=2))
        print("="*80 + "\n")
        
        final_story = str(model_resp.get("final_story", "") or "")
        choices = self._ensure_choices(model_resp.get("choices", []))

        # 地点变化：move 指令优先由后端裁决；对话回合允许模型建议，检查地点是否存在于数据库中
        location_delta = model_resp.get("location_delta", {}) if isinstance(model_resp.get("location_delta", {}), dict) else {}
        suggested_loc = str(location_delta.get("new_location", "") or "")
        loc_reason = str(location_delta.get("reason", "") or "")
        if action_type != "move" and suggested_loc:
            # 使用数据库检查地点是否存在，而不是图连通性
            if self.sqlite.location_exists(suggested_loc):
                game_state["player_location"] = suggested_loc
            else:
                loc_reason = (loc_reason + ("；" if loc_reason else "") + f"无效地点: {suggested_loc}").strip()

        # 时间推进：AI建议优先覆盖，无AI建议时使用后端规则
        time_delta = model_resp.get("time_delta", {}) if isinstance(model_resp.get("time_delta", {}), dict) else {}
        time_reason = str(time_delta.get("reason", "") or "")
        
        # 获取AI建议的推进段数
        ai_advance = int(time_delta.get("advance_segments", 0) or 0)
        
        if ai_advance > 0:
            # AI建议覆盖后端计算
            progress = {"advance_segments": ai_advance, "new_dialogue_counter": 0}
        else:
            # 无AI建议时使用后端规则
            progress = compute_time_progress(
                action_type=action_type,
                dialogue_actions_since_time_advance=int(game_state["dialogue_actions_since_time_advance"]),
                manual_advance=manual_time_advance,
            )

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
        
        # 时间推进时更新 current_turn 并触发调度器
        new_turn = int(game_state.get("current_turn", 0)) + 1
        
        # 先解析AI返回的移动指令（必须在 update_game_state 之前）
        self.parse_movement_json(model_resp, game_state)
        
        # 如果时间推进了，触发后台调度器
        if progress["advance_segments"] > 0:
            self.tick_schedule()
        
        # 最后更新游戏状态到数据库
        self.sqlite.update_game_state(
            current_month=time_result["month"],
            current_day=time_result["day"],
            time_of_day=time_result["time_of_day"],
            player_location=game_state["player_location"],
            dialogue_actions_since_time_advance=progress["new_dialogue_counter"],
            current_turn=new_turn,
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

    def process_turn_stream(self, user_action: str, manual_time_advance: int = 0, max_tokens: int = 2048):
        """真正的全链路流式处理引擎：边推文字、边拦截JSON、边更数据库"""
        self.bootstrap_demo_data()
        game_state = self.sqlite.get_game_state()
        action_type = self._resolve_action_type(user_action)
        action_payload = user_action

        # 1. 移动校验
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

        # 2. 构建提示词
        prompt = self._build_prompt_for_turn(user_action, max_tokens)
# ====== 新增：强力格式护栏（强迫AI分离文字和JSON） ======
        prompt += """
        
        ⚠️ 【最后强调：绝对的旁白视角限制】 ⚠️
        你现在的叙述视角死死绑定在“我”的认知里！
        面对系统状态中标记为“陌生人”或尚未自我介绍的NPC，你在接下来的描写中，绝对禁止以任何形式泄露其真实姓名，只能描写外貌！
        ⚠️ 【最高级强制格式指令】 ⚠️
        你的回复必须严格遵循以下两段式结构，绝对不能错乱，绝对不能把剧情写在 JSON 的字段里！

        （在这里直接输出精彩的小说剧情文本，不需要任何标题、前言或说明）

        ```json
        {
          "choices": ["选项1", "选项2", "选项3"],
          "location_delta": {"new_location": "合法的地点ID", "reason": "..."},
          "state_delta": {"changed_characters": [], "unlocked_settings": []},
          "time_delta": {"advance_segments": 1, "reason": "..."}
        }
        ```
        """
        # =======================================================
        # 3. 滑动窗口流拦截逻辑
        text_buffer = ""
        json_buffer = ""
        is_json_mode = False
        final_story_for_db = "" # 用于存入数据库的历史记录

        # 调用 api_caller 中的真实流！
        for chunk in self.llm._chat_stream(prompt, temperature=0.7, max_tokens=max_tokens):
            if not is_json_mode:
                text_buffer += chunk
                if "```json" in text_buffer:
                    parts = text_buffer.split("```json")
                    if parts[0]:
                        final_story_for_db += parts[0]
                        yield parts[0]
                    is_json_mode = True
                    json_buffer = parts[1]
                    text_buffer = ""
                else:
                    if len(text_buffer) > 7:
                        safe_text = text_buffer[:-7]
                        final_story_for_db += safe_text
                        yield safe_text
                        text_buffer = text_buffer[-7:]
            else:
                json_buffer += chunk

        if not is_json_mode and text_buffer:
            final_story_for_db += text_buffer
            yield text_buffer

        # 4. 后端静默解析 JSON 并更新核心数据库
        if is_json_mode:
            json_str = json_buffer.split("```")[0].strip()
            try:
                parsed_data = json.loads(json_str)
                
                # ====== 日志记录：打印AI返回的完整JSON ======
                print("\n" + "="*80)
                print("【AI 返回的完整 JSON 响应 (流式)】")
                print("="*80)
                print(json.dumps(parsed_data, ensure_ascii=False, indent=2))
                print("="*80 + "\n")
                
                choices = self._ensure_choices(parsed_data.get("choices", []))
                
                # --- 开始执行严格的数据库更新 ---
                location_delta = parsed_data.get("location_delta", {}) if isinstance(parsed_data.get("location_delta", {}), dict) else {}
                suggested_loc = str(location_delta.get("new_location", "") or "")
                if action_type != "move":
                    new_loc, _ = self._validate_location_delta(str(game_state["player_location"]), suggested_loc)
                    if new_loc:
                        game_state["player_location"] = new_loc

                progress = compute_time_progress(
                    action_type=action_type,
                    dialogue_actions_since_time_advance=int(game_state["dialogue_actions_since_time_advance"]),
                    manual_advance=manual_time_advance,
                )
                time_result = advance_time(
                    month=int(game_state["current_month"]),
                    day=int(game_state["current_day"]),
                    time_of_day=str(game_state["time_of_day"]),
                    steps=int(progress["advance_segments"]),
                )

                state_delta = parsed_data.get("state_delta", {}) if isinstance(parsed_data.get("state_delta", {}), dict) else {}
                self._apply_state_delta(state_delta, present_role_ids=visible_roles)

                self.sqlite.save_turn("user", user_action, action_type)
                self.sqlite.save_turn("assistant", final_story_for_db.strip(), "narration")

                new_turn = int(game_state.get("current_turn", 0)) + 1
                self.sqlite.update_game_state(
                    current_month=time_result["month"],
                    current_day=time_result["day"],
                    time_of_day=time_result["time_of_day"],
                    player_location=game_state["player_location"],
                    dialogue_actions_since_time_advance=progress["new_dialogue_counter"],
                    current_turn=new_turn,
                )

                if progress["advance_segments"] > 0:
                    self.tick_schedule()

                self.parse_movement_json(parsed_data, game_state)
                new_state = self.sqlite.get_game_state()
                self.event_bus.evaluate_and_trigger(new_state)
                self._maybe_compact_history()

                # 将选项以特殊标记推送给前端渲染按钮
                if choices:
                    yield "\n\n[CHOICES]" + json.dumps(choices, ensure_ascii=False)

            except Exception as e:
                print(f"后端解析 JSON 失败: {e}\n原文: {json_str}")
                yield "\n\n[CHOICES]" + json.dumps(["继续观察", "主动交涉", "保持现状"], ensure_ascii=False)

    def _build_prompt_for_turn(self, user_action: str, max_tokens: int = 2048) -> str:
        """构建回合提示词（供流式调用使用）"""
        self.bootstrap_demo_data()
        game_state = self.sqlite.get_game_state()
        
        # 解析用户行动
        action_type = self._resolve_action_type(user_action)
        action_payload = user_action
        
        # 获取当前在场NPC
        present_npcs = self._get_present_npcs(game_state)
        player_char_id = self.sqlite.get_player_character_id()
        visible_roles = [player_char_id] + [str(n.get("char_id", "")) for n in present_npcs if str(n.get("char_id", ""))]
        
        # 构建各层提示词
        rules_layer = self._format_rules_layer()
        base_settings_layer = self._format_base_settings_layer()
        special_settings_layer = self._format_special_settings_layer(visible_roles)
        recap_layer = self._format_recap_layer()
        state_layer = self._format_state_layer(game_state, present_npcs)
        user_layer = f"玩家行动：{action_payload}"
        
        return build_single_pass_prompt(
            rules_layer=rules_layer,
            base_settings_layer=base_settings_layer,
            special_settings_layer=special_settings_layer,
            recap_layer=recap_layer,
            state_layer=state_layer,
            user_layer=user_layer,
            max_tokens=max_tokens,
        )

    def stream_turn(self, user_action: str, manual_time_advance: int = 0):
        result = self.process_turn(user_action=user_action, manual_time_advance=manual_time_advance)
        for chunk in self.llm.stream_text(result["final_story"]):
            yield chunk
        yield "\n[CHOICES] " + " | ".join(result["choices"])
