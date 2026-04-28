#!/usr/bin/env python3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[0]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    print("导入数据库模块...")
    from database.sqlite_db import SQLiteDB
    print("✓ 数据库模块导入成功")
    
    print("导入引擎模块...")
    from engine import InteractiveNovelEngine
    print("✓ 引擎模块导入成功")
    
    print("导入API路由模块...")
    from api.routes import router, StartGameRequest, StartGameResponse
    print("✓ API路由模块导入成功")
    
    print("\n" + "="*50)
    print("✅ 所有模块导入成功，无语法错误")
    print("="*50)
    
except Exception as e:
    print(f"\n❌ 导入失败：{e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)