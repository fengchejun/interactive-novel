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
from database.vector_db import LocalVectorDB, chunk_text


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", "_", value.strip().lower())
    return cleaned.strip("_") or "unknown_role"


def import_one_file_json(file_path: Path, sqlite: SQLiteDB, vector: LocalVectorDB) -> Dict[str, int]:
    content = file_path.read_text(encoding="utf-8").strip()
    if content.startswith("```json"):
        content = content.replace("```json", "", 1).replace("```", "").strip()

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        print(f"[错误] {file_path.name} 不是有效的 JSON 格式")
        return {"characters": 0, "vector_chunks": 0}

    character_count = 0
    vector_chunks: List[str] = []
    vector_metas: List[Dict[str, str]] = []

    for char in data.get("characters", []):
        if not isinstance(char, dict) or "name" not in char:
            continue
        sqlite.upsert_character(
            char_id=slugify(str(char["name"])),
            name=str(char["name"]),
            location=str(char.get("current_location", "unknown")),
            status_tags=list(char.get("status_tags", ["init"])),
            known_info=["all"],
        )
        character_count += 1

    for lore in data.get("world_lore", []):
        if not isinstance(lore, dict):
            continue
        lore_content = str(lore.get("content", "")).strip()
        if not lore_content:
            continue
        chunks = chunk_text(lore_content, chunk_size=420, overlap=80)
        for idx, ch in enumerate(chunks):
            vector_chunks.append(ch)
            vector_metas.append(
                {
                    "type": "world_lore",
                    "category": str(lore.get("category", "general")),
                    "keyword": str(lore.get("keyword", "")),
                    "source_file": file_path.name,
                    "chunk_index": str(idx),
                    "known_by": "all",
                }
            )

    if vector_chunks:
        vector.add_documents(vector_chunks, vector_metas)

    return {"characters": character_count, "vector_chunks": len(vector_chunks)}


def discover_json_files(raw_dir: Path) -> List[Path]:
    return sorted(raw_dir.rglob("*.json"))


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化小说 JSON 数据到 SQLite + 向量库")
    parser.add_argument("--raw-dir", default=str(Path(settings.project_root) / "data" / "raw"))
    parser.add_argument("--reset", action="store_true", help="重建向量库目录/文件")
    parser.add_argument(
        "--report-json",
        default=str(Path(settings.project_root) / "data" / "import_result.json"),
        help="导入结果输出 JSON 路径",
    )
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)

    if args.reset and os.path.exists(settings.vector_store_path):
        if os.path.isdir(settings.vector_store_path):
            shutil.rmtree(settings.vector_store_path)
        else:
            os.remove(settings.vector_store_path)

    sqlite = SQLiteDB(settings.sqlite_path)
    vector = LocalVectorDB(settings.vector_store_path)

    files = discover_json_files(raw_dir)
    if not files:
        print(f"[INFO] 未在 {raw_dir} 找到 .json 文件。")
        print("[INFO] 请将 AI 提取后的 JSON 放入 data/raw 后重新运行。")
        return

    total_characters = 0
    total_chunks = 0
    file_results: List[Dict[str, object]] = []

    for f in files:
        result = import_one_file_json(f, sqlite, vector)
        total_characters += result["characters"]
        total_chunks += result["vector_chunks"]
        file_results.append(
            {
                "file": f.name,
                "characters": result["characters"],
                "vector_chunks": result["vector_chunks"],
            }
        )
        print(
            f"[OK] {f.name}: characters={result['characters']}, "
            f"chunks={result['vector_chunks']}"
        )

    report = {
        "files_count": len(files),
        "characters_upserted": total_characters,
        "vector_chunks_added": total_chunks,
        "sqlite_path": settings.sqlite_path,
        "vector_store_path": settings.vector_store_path,
        "files": file_results,
    }
    report_path = Path(args.report_json)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n[SUMMARY]")
    print(f"files={len(files)}")
    print(f"characters_upserted={total_characters}")
    print(f"vector_chunks_added={total_chunks}")
    print(f"sqlite_path={settings.sqlite_path}")
    print(f"vector_store_path={settings.vector_store_path}")
    print(f"report_json={report_path}")


if __name__ == "__main__":
    main()
