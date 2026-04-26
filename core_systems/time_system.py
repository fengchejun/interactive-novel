from typing import Dict, List


TIME_SEGMENTS: List[str] = ["morning", "noon", "afternoon", "dusk", "night", "late_night"]


def advance_time(month: int, day: int, time_of_day: str, steps: int) -> Dict[str, int]:
    if steps <= 0:
        return {"month": month, "day": day, "time_of_day": time_of_day}

    try:
        idx = TIME_SEGMENTS.index(time_of_day)
    except ValueError:
        idx = 0

    for _ in range(steps):
        idx += 1
        if idx >= len(TIME_SEGMENTS):
            idx = 0
            day += 1
            if day > 30:
                day = 1
                month += 1
                if month > 12:
                    month = 1
    return {"month": month, "day": day, "time_of_day": TIME_SEGMENTS[idx]}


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
