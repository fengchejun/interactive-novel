#!/usr/bin/env python3
import os
import sys
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[0]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import settings
from database.sqlite_db import SQLiteDB
from engine import InteractiveNovelEngine


def test_scenario_a_existing_character():
    print("\n=== 场景A：绑定已有角色 ===")
    
    test_db_path = settings.sqlite_path.replace(".db", "_test_a.db")
    if os.path.exists(test_db_path):
        os.remove(test_db_path)
    
    engine = InteractiveNovelEngine()
    engine.sqlite.db_path = test_db_path
    engine.sqlite._init_schema()
    
    engine.sqlite.upsert_character("lia", "莉亚", "town_square", ["冷静"], ["all"])
    
    result = engine.start_game(
        name="莉亚",
        identity="冷静的向导",
        initial_location="town_square",
        public_background="她是城镇的向导",
        secret="她其实是古代魔法师的后裔"
    )
    
    assert result["mode"] == "existing", f"Expected 'existing', got {result['mode']}"
    assert result["player_char_id"] == "lia", f"Expected 'lia', got {result['player_char_id']}"
    assert result["player_name"] == "莉亚", f"Expected '莉亚', got {result['player_name']}"
    assert result["current_location"] == "town_square", f"Expected 'town_square', got {result['current_location']}"
    
    player_id = engine.sqlite.get_player_character_id()
    assert player_id == "lia", f"Expected player_id to be 'lia', got {player_id}"
    
    game_state = engine.sqlite.get_game_state()
    assert game_state["player_location"] == "town_square", f"Expected player_location to be 'town_square', got {game_state['player_location']}"
    
    os.remove(test_db_path)
    print("✓ 场景A测试通过：成功绑定已有角色")


def test_scenario_b_new_character():
    print("\n=== 场景B：创建新角色 ===")
    
    test_db_path = settings.sqlite_path.replace(".db", "_test_b.db")
    if os.path.exists(test_db_path):
        os.remove(test_db_path)
    
    engine = InteractiveNovelEngine()
    engine.sqlite.db_path = test_db_path
    engine.sqlite._init_schema()
    
    result = engine.start_game(
        name="艾瑞克",
        identity="冒险者",
        initial_location="start_village",
        public_background="一名来自北方的年轻冒险者",
        secret="他的家族与古代遗迹有神秘联系"
    )
    
    assert result["mode"] == "created", f"Expected 'created', got {result['mode']}"
    assert result["player_name"] == "艾瑞克", f"Expected '艾瑞克', got {result['player_name']}"
    assert result["current_location"] == "start_village", f"Expected 'start_village', got {result['current_location']}"
    
    char = engine.sqlite.get_character_by_name("艾瑞克")
    assert char is not None, "Character should exist"
    assert char["name"] == "艾瑞克", f"Expected name to be '艾瑞克', got {char['name']}"
    assert char["current_location"] == "start_village", f"Expected location to be 'start_village', got {char['current_location']}"
    
    player_id = engine.sqlite.get_player_character_id()
    assert player_id == char["char_id"], f"Expected player_id to be {char['char_id']}, got {player_id}"
    
    os.remove(test_db_path)
    print("✓ 场景B测试通过：成功创建新角色")


def test_scenario_c_npc_exclusion():
    print("\n=== 场景C：玩家角色不出现在NPC列表 ===")
    
    test_db_path = settings.sqlite_path.replace(".db", "_test_c.db")
    if os.path.exists(test_db_path):
        os.remove(test_db_path)
    
    engine = InteractiveNovelEngine()
    engine.sqlite.db_path = test_db_path
    engine.sqlite._init_schema()
    
    engine.sqlite.upsert_character("npc_1", "NPC1", "town_square", ["正常"], ["all"])
    engine.sqlite.upsert_character("npc_2", "NPC2", "town_square", ["正常"], ["all"])
    
    result = engine.start_game(
        name="NPC1",
        identity="测试NPC",
        initial_location="town_square",
        public_background="一个测试用的NPC",
        secret=""
    )
    
    game_state = engine.sqlite.get_game_state()
    present_npcs = engine._get_present_npcs(game_state)
    
    npc_ids = [npc["char_id"] for npc in present_npcs]
    assert result["player_char_id"] not in npc_ids, f"Player character {result['player_char_id']} should not be in NPC list"
    assert "npc_2" in npc_ids, "NPC2 should still be present"
    
    os.remove(test_db_path)
    print("✓ 场景C测试通过：玩家角色不出现在NPC列表中")


def test_scenario_d_backward_compatibility():
    print("\n=== 场景D：旧存档兼容性 ===")
    
    test_db_path = settings.sqlite_path.replace(".db", "_test_d.db")
    if os.path.exists(test_db_path):
        os.remove(test_db_path)
    
    engine = InteractiveNovelEngine()
    engine.sqlite.db_path = test_db_path
    engine.sqlite._init_schema()
    
    player_id = engine.sqlite.get_player_character_id()
    assert player_id == "role_player", f"Expected default player_id to be 'role_player', got {player_id}"
    
    game_state = engine.sqlite.get_game_state()
    assert "player_char_id" in game_state, "player_char_id should exist in game state"
    assert game_state["player_char_id"] == "role_player", f"Expected default player_char_id to be 'role_player', got {game_state['player_char_id']}"
    
    os.remove(test_db_path)
    print("✓ 场景D测试通过：旧存档兼容性正常")


def test_name_normalization():
    print("\n=== 测试：名字归一化 ===")
    
    test_db_path = settings.sqlite_path.replace(".db", "_test_name.db")
    if os.path.exists(test_db_path):
        os.remove(test_db_path)
    
    engine = InteractiveNovelEngine()
    engine.sqlite.db_path = test_db_path
    engine.sqlite._init_schema()
    
    engine.sqlite.upsert_character("char_1", "  莉亚  ", "town_square", ["冷静"], ["all"])
    
    char = engine.sqlite.get_character_by_name("莉亚")
    assert char is not None, "Should find character with trimmed name"
    assert char["char_id"] == "char_1", f"Expected 'char_1', got {char['char_id']}"
    
    char = engine.sqlite.get_character_by_name("  莉亚  ")
    assert char is not None, "Should find character with spaces"
    
    os.remove(test_db_path)
    print("✓ 名字归一化测试通过")


def main():
    print("开始测试开局选角与建角功能...")
    
    try:
        test_scenario_a_existing_character()
        test_scenario_b_new_character()
        test_scenario_c_npc_exclusion()
        test_scenario_d_backward_compatibility()
        test_name_normalization()
        
        print("\n" + "="*50)
        print("✅ 所有测试通过！")
        print("="*50)
        
    except AssertionError as e:
        print(f"\n❌ 测试失败：{e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ 测试出错：{e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()