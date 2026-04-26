import os
from typing import Any, Dict, List, Optional

from config import settings
from core_systems.event_bus import EventBus
from core_systems.location_sys import LocationSystem
from core_systems.time_system import advance_time, compute_time_progress
from database.sqlite_db import SQLiteDB
from database.vector_db import LocalVectorDB, chunk_text
from llm_engine.api_caller import LLMCaller
from llm_engine.prompts import (
    build_first_pass_prompt,
    build_second_pass_prompt,
    build_summary_prompt,
)


class InteractiveNovelEngine:
    def __init__(self) -> None:
        os.makedirs(settings.data_dir, exist_ok=True)
        self.sqlite = SQLiteDB(settings.sqlite_path)
        self.vector = LocalVectorDB(settings.vector_store_path)
        self.llm = LLMCaller(api_key=settings.llm_api_key, model_name=settings.llm_model_name)
        self.location = LocationSystem()
        self.event_bus = EventBus(self.sqlite)

    def bootstrap_demo_data(self) -> None:
        if self.vector.docs:
            return
        world = "艾尔德拉大陆由王国、学院和遗迹组成。魔法学院重视秩序，旧遗迹潜藏古代符文。"
        character = "莉亚是学院见习法师，谨慎冷静，常在黄昏出现在城镇广场收集情报。"
        chunks = chunk_text(world) + chunk_text(character)
        metas = [{"type": "world", "known_by": "all"} for _ in chunk_text(world)] + [
            {"type": "character", "known_by": "all"} for _ in chunk_text(character)
        ]
        self.vector.add_documents(chunks, metas)
        self.sqlite.upsert_character("role_player", "玩家", "start_village", ["normal"], ["all"])
        self.sqlite.upsert_character("lia", "莉亚", "town_square", ["calm"], ["all"])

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

        recent_turns = self.sqlite.get_recent_turns(settings.recent_history_turns)
        summaries = self.sqlite.get_summaries(limit=3)
        first_prompt = build_first_pass_prompt(
            world_basics="已加载世界设定",
            character_basics="已加载角色基础档案",
            summaries=summaries,
            recent_dialogue=[{"role": t.role, "content": t.content} for t in recent_turns],
            user_action=action_payload,
        )
        first = self.llm.call_first_pass(first_prompt, action_payload)

        keywords = " ".join(first.get("retrieval_keywords", []))
        retrieved = self.vector.query(keywords, top_k=3)
        retrieved_context = "\n".join([r["text"] for r in retrieved]) if retrieved else "无额外检索内容"

        second_prompt = build_second_pass_prompt(
            draft_story=str(first.get("draft_story", "")),
            retrieved_context=retrieved_context,
            state_snapshot={k: str(v) for k, v in game_state.items()},
            user_action=action_payload,
        )
        second = self.llm.call_second_pass(second_prompt, str(first.get("draft_story", "")), retrieved_context)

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

        self.sqlite.save_turn("user", user_action, action_type)
        self.sqlite.save_turn("assistant", str(second["final_story"]), "narration")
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
            "final_story": second["final_story"],
            "choices": second["choices"],
            "game_state": new_state,
            "retrieval_keywords": first.get("retrieval_keywords", []),
            "fired_events": fired_events,
        }

    def stream_turn(self, user_action: str, manual_time_advance: int = 0):
        result = self.process_turn(user_action=user_action, manual_time_advance=manual_time_advance)
        for chunk in self.llm.stream_text(result["final_story"]):
            yield chunk
        yield "\n[CHOICES] " + " | ".join(result["choices"])
