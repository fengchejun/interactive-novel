import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import settings
from database.sqlite_db import SQLiteDB


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", "_", value.strip().lower())
    return cleaned.strip("_") or "unknown_role"


def normalize_status_tags(tags: List[object]) -> List[str]:
    mapping = {
        "calm": "冷静",
        "curious": "好奇",
        "guarded": "戒备",
        "wounded": "受伤",
        "task_assigned": "已接任务",
        "normal": "正常",
        "init": "初始",
    }
    result: List[str] = []
    for t in tags:
        s = str(t).strip()
        if not s:
            continue
        result.append(mapping.get(s.lower(), s))
    return result or ["初始"]


def _normalize_known_by(value: object, default_role: str) -> List[str]:
    # raw JSON may contain: "all" | ["all"] | ["role_a", "role_b"] | "role_a"
    if value is None:
        return [default_role]
    if isinstance(value, str):
        s = value.strip()
        return ["all"] if s == "all" else [s]
    if isinstance(value, list):
        items = [str(x).strip() for x in value if str(x).strip()]
        return ["all"] if "all" in items else items
    return [default_role]


def import_one_file_json(file_path: Path, sqlite: SQLiteDB) -> Dict[str, int]:
    content = file_path.read_text(encoding="utf-8").strip()
    if content.startswith("```json"):
        content = content.replace("```json", "", 1).replace("```", "").strip()

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        print(f"[错误] {file_path.name} 不是有效的 JSON 格式")
        return {"characters": 0, "events": 0, "base_settings_added": 0, "special_settings_added": 0, "access_grants": 0}

    character_count = 0
    event_count = 0
    base_settings_added = 0
    special_settings_added = 0
    access_grants = 0

    for char in data.get("characters", []):
        if not isinstance(char, dict) or "name" not in char:
            continue
        char_id = str(char.get("role_id") or slugify(str(char["name"])))
        sqlite.upsert_character(
            char_id=char_id,
            name=str(char["name"]),
            location=str(char.get("current_location_id", char.get("current_location", "unknown"))),
            status_tags=normalize_status_tags(list(char.get("status_tags", ["初始"]))),
            known_info=["all"],
        )
        character_count += 1

        # 角色基础信息（第二层：基础设定层，全员可见，纯文本注入提示词）
        for idx, text in enumerate(char.get("public_info", []) or []):
            s = str(text).strip()
            if not s:
                continue
            setting_id = f"{char_id}_public_{idx}"
            sqlite.upsert_base_setting(setting_id=setting_id, category="character_base", content=s)
            base_settings_added += 1

        # 角色深层信息（第三层：特殊设定层，按权限注入提示词）
        for sec in char.get("secret_info", []) or []:
            if not isinstance(sec, dict):
                continue
            if not sec.get("content"):
                continue
            info_id = str(sec.get("info_id") or f"{char_id}_secret_{idx}")
            content_text = str(sec.get("content", "")).strip()
            if not content_text:
                continue
            sqlite.upsert_special_setting(setting_id=info_id, category="character_secret", content=content_text, is_public=False)
            special_settings_added += 1
            known_by = _normalize_known_by(sec.get("known_by"), default_role=char_id)
            if "all" in known_by:
                sqlite.set_special_setting_public(info_id, True)
            else:
                sqlite.grant_setting_access_many(info_id, known_by)
                access_grants += len(known_by)

    for lore in data.get("world_lore", []):
        if not isinstance(lore, dict):
            continue
        lore_content = str(lore.get("content", "")).strip()
        if not lore_content:
            continue
        category = str(lore.get("category", "general"))
        setting_id = str(lore.get("lore_id") or f"lore_{slugify(str(lore.get('keyword') or category))}_{file_path.stem}")
        known_by = _normalize_known_by(lore.get("known_by", "all"), default_role="all")
        if "all" in known_by:
            sqlite.upsert_base_setting(setting_id=setting_id, category=f"world_lore:{category}", content=lore_content)
            base_settings_added += 1
        else:
            sqlite.upsert_special_setting(setting_id=setting_id, category=f"world_lore:{category}", content=lore_content, is_public=False)
            special_settings_added += 1
            sqlite.grant_setting_access_many(setting_id, known_by)
            access_grants += len(known_by)

    for event in data.get("story_events", []):
        if not isinstance(event, dict):
            continue
        event_id = str(event.get("event_id", "")).strip()
        if not event_id:
            continue
        trigger_rule = dict(event.get("trigger_conditions", {}) or {})
        if isinstance(event.get("time_hint"), dict):
            trigger_rule["time_hint"] = event["time_hint"]
        if event.get("location_id"):
            trigger_rule["player_location"] = event["location_id"]
        effect = dict(event.get("effects", {}) or {})
        effect["title"] = str(event.get("title", ""))
        effect["summary"] = str(event.get("summary", ""))
        effect["participants"] = list(event.get("participants", []) or [])
        sqlite.upsert_event_definition(
            event_id=event_id,
            event_type=str(event.get("event_type", "random")),
            trigger_rule=trigger_rule,
            effect=effect,
            enabled=True,
        )
        event_count += 1

    return {
        "characters": character_count,
        "events": event_count,
        "base_settings_added": base_settings_added,
        "special_settings_added": special_settings_added,
        "access_grants": access_grants,
    }


def discover_json_files(raw_dir: Path) -> List[Path]:
    return sorted(raw_dir.rglob("*.json"))


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化小说 JSON 数据到 SQLite（规则层/基础设定/特殊设定）")
    parser.add_argument("--raw-dir", default=str(Path(settings.project_root) / "data" / "raw"))
    parser.add_argument("--reset", action="store_true", help="删除并重建 SQLite 数据库文件")
    parser.add_argument("--rules-file", default=str(Path(settings.project_root) / "data" /"规则层.txt"), help="规则层文本文件路径")
    
    parser.add_argument(
        "--report-json",
        default=str(Path(settings.project_root) / "data" / "import_result.json"),
        help="导入结果输出 JSON 路径",
    )
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)

    if args.reset and os.path.exists(settings.sqlite_path):
        os.remove(settings.sqlite_path)

    sqlite = SQLiteDB(settings.sqlite_path)

    # 导入规则层（第一层）
    rules_path = Path(args.rules_file)
    if rules_path.exists():
        rules_text = rules_path.read_text(encoding="utf-8").strip()
        if rules_text:
            sqlite.upsert_static_rule("rules_layer", rules_text)

    files = discover_json_files(raw_dir)
    if not files:
        print(f"[INFO] 未在 {raw_dir} 找到 .json 文件。")
        print("[INFO] 请将 AI 提取后的 JSON 放入 data/raw 后重新运行。")
        return

    total_characters = 0
    total_events = 0
    total_base_settings = 0
    total_special_settings = 0
    total_access_grants = 0
    file_results: List[Dict[str, object]] = []

    for f in files:
        result = import_one_file_json(f, sqlite)
        total_characters += result["characters"]
        total_events += result["events"]
        total_base_settings += result["base_settings_added"]
        total_special_settings += result["special_settings_added"]
        total_access_grants += result["access_grants"]
        file_results.append(
            {
                "file": f.name,
                "characters": result["characters"],
                "events": result["events"],
                "base_settings_added": result["base_settings_added"],
                "special_settings_added": result["special_settings_added"],
                "access_grants": result["access_grants"],
            }
        )
        print(
            f"[OK] {f.name}: characters={result['characters']}, "
            f"events={result['events']}, base_settings={result['base_settings_added']}, "
            f"special_settings={result['special_settings_added']}, access_grants={result['access_grants']}"
        )

    report = {
        "files_count": len(files),
        "characters_upserted": total_characters,
        "events_upserted": total_events,
        "base_settings_added": total_base_settings,
        "special_settings_added": total_special_settings,
        "access_grants_added": total_access_grants,
        "sqlite_path": settings.sqlite_path,
        "rules_file": str(rules_path),
        "files": file_results,
    }
    report_path = Path(args.report_json)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n[SUMMARY]")
    print(f"files={len(files)}")
    print(f"characters_upserted={total_characters}")
    print(f"events_upserted={total_events}")
    print(f"base_settings_added={total_base_settings}")
    print(f"special_settings_added={total_special_settings}")
    print(f"access_grants_added={total_access_grants}")
    print(f"sqlite_path={settings.sqlite_path}")
    print(f"report_json={report_path}")


if __name__ == "__main__":
    main()
