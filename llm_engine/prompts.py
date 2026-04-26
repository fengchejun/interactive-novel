from typing import Dict, List


def build_first_pass_prompt(
    world_basics: str,
    character_basics: str,
    summaries: List[str],
    recent_dialogue: List[Dict[str, str]],
    user_action: str,
) -> str:
    summary_text = "\n".join([f"- {s}" for s in summaries]) if summaries else "暂无历史摘要"
    dialogue_text = "\n".join([f"{d['role']}: {d['content']}" for d in recent_dialogue]) if recent_dialogue else "暂无最近对话"
    return f"""
你是互动小说引擎。
请先基于已有信息生成剧情草稿，并提取你需要进一步检索的关键词。

[基础世界观]
{world_basics}

[角色基础信息]
{character_basics}

[历史摘要]
{summary_text}

[最近对话]
{dialogue_text}

[玩家行动]
{user_action}

请以 JSON 输出，字段如下：
{{
  "draft_story": "剧情草稿",
  "retrieval_keywords": ["关键词1", "关键词2", "关键词3"]
}}
""".strip()


def build_second_pass_prompt(
    draft_story: str,
    retrieved_context: str,
    state_snapshot: Dict[str, str],
    user_action: str,
) -> str:
    return f"""
你是互动小说引擎。根据草稿和补充设定，输出最终剧情并给出状态变化。

[玩家行动]
{user_action}

[剧情草稿]
{draft_story}

[检索到的详细设定]
{retrieved_context}

[当前状态]
{state_snapshot}

请以 JSON 输出：
{{
  "final_story": "最终剧情文本",
  "choices": ["预设行动1", "预设行动2", "预设行动3"],
  "time_delta": {{"advance_segments": 0, "reason": ""}},
  "location_delta": {{"new_location": "", "reason": ""}},
  "state_delta": {{"changed_characters": []}}
}}
""".strip()


def build_summary_prompt(history_text: str) -> str:
    return f"""
请将以下对话记录压缩为不超过150字的剧情摘要，突出关键事件、角色关系变化与未完成目标：
{history_text}
""".strip()
