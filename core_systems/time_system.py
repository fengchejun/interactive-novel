from typing import Dict, List


TIME_SEGMENTS: List[str] = ["morning", "noon", "afternoon", "dusk", "night", "late_night"]


def advance_time(month: int, day: int, time_of_day: str, steps: int) -> Dict[str, int]:
    if steps <= 0:
        return {"month": month, "day": day, "time_of_day": time_of_day}

    try:
        idx = TIME_SEGMENTS.index(time_of_day)
    except ValueError:
        idx = 0

    # 计算总段数：当前段索引 + 推进段数
    total_segments = idx + steps
    
    # 计算天数增加：每6段=1天，超过6段的部分进天数
    days_to_add = total_segments // len(TIME_SEGMENTS)
    remaining_segments = total_segments % len(TIME_SEGMENTS)
    
    # 如果刚好整除（remaining_segments == 0），说明推进后正好到下一天的开始
    if remaining_segments == 0:
        days_to_add -= 1
        remaining_segments = len(TIME_SEGMENTS)
    
    # 更新日期
    day += days_to_add
    while day > 30:
        day -= 30
        month += 1
        while month > 12:
            month -= 12
    
    return {"month": month, "day": day, "time_of_day": TIME_SEGMENTS[remaining_segments - 1]}


def compute_time_progress(
    action_type: str,
    dialogue_actions_since_time_advance: int,
    manual_advance: int = 0,
) -> Dict[str, int]:
    if manual_advance > 0:
        return {"advance_segments": manual_advance, "new_dialogue_counter": 0}

    if action_type == "move":
        return {"advance_segments": 1, "new_dialogue_counter": 0}

    if action_type == "dialogue":
        counter = dialogue_actions_since_time_advance + 1
        if counter >= 3:
            return {"advance_segments": 1, "new_dialogue_counter": 0}
        return {"advance_segments": 0, "new_dialogue_counter": counter}

    return {"advance_segments": 0, "new_dialogue_counter": dialogue_actions_since_time_advance}
