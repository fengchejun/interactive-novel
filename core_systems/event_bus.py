import json
from typing import Any, Dict, List

from database.sqlite_db import SQLiteDB


class EventBus:
    def __init__(self, db: SQLiteDB) -> None:
        self.db = db

    def _check_rule(self, rule: Dict[str, Any], context: Dict[str, Any]) -> bool:
        required_time = rule.get("time_of_day")
        if required_time and context.get("time_of_day") != required_time:
            return False
        min_day = rule.get("min_day")
        if min_day and int(context.get("current_day", 0)) < int(min_day):
            return False
        required_location = rule.get("player_location")
        if required_location and context.get("player_location") != required_location:
            return False
        return True

    def evaluate_and_trigger(self, context: Dict[str, Any]) -> List[str]:
        fired: List[str] = []
        for event in self.db.get_enabled_events():
            rule = json.loads(event["trigger_rule_json"])
            if not self._check_rule(rule, context):
                continue
            effect = json.loads(event["effect_json"])
            payload = {"context": context, "effect": effect}
            self.db.log_event(event["event_id"], payload)
            fired.append(event["event_id"])
        return fired
