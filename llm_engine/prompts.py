from typing import Dict, List


def build_single_pass_prompt(
    rules_layer: str,
    base_settings_layer: str,
    special_settings_layer: str,
    recap_layer: str,
    state_layer: str,
    user_layer: str,
    max_tokens: int = 20480,
) -> str:
    """
    单次提示词（六层结构）：一次性生成剧情文本 + 结构化状态变化。

    重要约束：
    - 返回必须是“单个 JSON 对象”，不要输出 markdown 代码块。
    - 严格遵守信息隔离：NPC 发言/行为只能基于第二层与第五层显式授权的特殊设定。
    """
    # 根据 max_tokens 计算目标字数（中文：1 token ≈ 1.5-2 字，预留 200 token 给 JSON 结构）
    target_words = int((max_tokens - 200) * 1.5)
    
    return f"""
你是一个专业的“可互动小说游戏引擎”与“跑团Game Master（GM）”。
你的核心任务是根据预设的世界观、人物设定以及用户的行动，实时推演并生成高质量的互动剧情。

你必须绝对遵循以下六层输入信息，不可跨层捏造，不可泄露未授权信息。

========================
[第一层：基础规则层 | 静态]
{rules_layer}

========================
[第二层：基础设定层 | 静态 | 全员默认可见]
{base_settings_layer}

========================
[第三层：特殊设定层 | 半静态 | 已按权限过滤后的纯文本]
{special_settings_layer}

========================
[第四层：前文回顾层 | 动态]
{recap_layer}

========================
[第五层：状态层 | 动态]
{state_layer}

========================
[第六层：用户层 | 动态]
{user_layer}

========================
[输出要求]
1) 你的输出必须是“单个 JSON 对象”，不要输出多余解释文字、不要输出 markdown 代码块。
2) 所有文本必须为中文。
3) 你必须输出 3 个预设行动选项（choices 数组长度必须为 3）。
4) 严禁幻觉：不得创造第二层/第三层未出现的关键地点、势力、魔法体系、重要历史事件、关键 NPC。
5) 信息隔离（极度重要）：NPC 的发言与行为，只能基于第二层公开信息，以及第五层中“该 NPC 已授权的特殊设定 ID”所对应的内容；不得剧透未授权秘密。
6) 字数要求：final_story 字段的内容应尽可能详细丰富，控制在 {target_words} 字左右。请充分展开描述场景细节、角色心理活动、环境氛围、对话内容和情节发展，确保剧情完整且引人入胜。
7) 叙事风格：采用沉浸式第一人称视角，注重细节描写和情感表达，让玩家能够身临其境地感受到故事的发展。

[时间系统说明]
- 时间片段定义：morning → noon → afternoon → dusk → night → late_night（共6段）
- 时间换算：6段 = 1天，推进超过6段会自动进位到下一天
- advance_segments: 建议推进的时间片段数（0-12）。0=不推进，1=推进一个时间段，6=推进一天，7=推进一天加一个时间段。
- 当发生以下情况时可以建议推进时间：角色进行了长时间对话/活动、场景切换或旅行、剧情需要时间流逝。
- 注意：你建议的 advance_segments 会直接覆盖后端规则，成为最终的时间推进量。

[地点移动说明]
- new_location: 建议玩家移动到的新地点ID（必须是第二层设定中存在的合法地点）。
- 移动必须符合地理连通性约束，非法移动将被拒绝。

请严格按以下 JSON 格式返回：
{{
  "final_story": "纯文本剧情（可包含 A/B/C 三个选项的自然语言展示）",
  "choices": ["选项1", "选项2", "选项3"],
  "time_delta": {{"time_of_day": "morning", "reason": ""}},
  "location_delta": {{"new_location": "", "reason": ""}},
  "state_delta": {{
    "changed_characters": [
      {{
        "char_id": "",
        "status_tags_add": [],
        "status_tags_remove": [],
        "location_override": "",
        "behavior_override": "",
        "relationship_updates": [{{"target_char_id": "", "affinity_delta": 0, "desc_append": ""}}],
        "reason": ""
      }}
    ],
    "unlocked_settings": [{{"setting_id": "", "role_ids": [""]}}],
    "inventory_delta": [{{"owner_char_id": "", "item_id": "", "quantity_delta": 1, "reason": ""}}]
  }},
  "validation_flags": {{"world_constraint_ok": true, "info_isolation_ok": true, "format_ok": true}}
}}
""".strip()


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

[时间系统说明]
- advance_segments: 建议推进的时间片段数（0-3）。0=不推进，1=推进一个时间段。
- 当角色进行长时间活动、场景切换或剧情需要时可以建议推进时间。

请以 JSON 输出：
{{
  "final_story": "最终剧情文本",
  "choices": ["预设行动1", "预设行动2", "预设行动3"],
  "time_delta": {{"advance_segments": 0, "reason": ""}},
  "location_delta": {{"new_location": "", "reason": ""}},
  "state_delta": {{"changed_characters": []}}
}}

额外要求：
1) 所有输出文本都使用中文。
2) 角色状态标签请使用中文词汇（例如：冷静、好奇、受伤、戒备），避免英文标签。
""".strip()


def build_summary_prompt(history_text: str) -> str:
    return f"""
请将以下对话记录压缩为不超过150字的剧情摘要，突出关键事件、角色关系变化与未完成目标：
{history_text}
""".strip()
