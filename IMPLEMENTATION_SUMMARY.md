# 开局选角与建角功能实现总结

## 实现概述
成功实现了按名字选择/创建角色的开局功能，支持绑定已有角色或创建新角色，并确保玩家控制的角色不会以NPC身份重复出场。

## 主要变更

### 1. 数据库层 (database/sqlite_db.py)

#### 1.1 Schema扩展
- 在 `Game_State` 表中新增 `player_char_id` 字段
- 默认值设为 `'role_player'`，确保向后兼容
- 使用 `ALTER TABLE` 逻辑的 `CREATE TABLE IF NOT EXISTS` 自动处理

#### 1.2 新增方法
- `get_character_by_name(name: str)`: 按名字精确查询角色，支持空格归一化
- `set_player_character(char_id: str)`: 设置玩家控制的角色ID
- `get_player_character_id() -> str`: 获取当前玩家控制的角色ID

### 2. 引擎层 (engine.py)

#### 2.1 重构初始化逻辑
- 将 `bootstrap_demo_data()` 拆分为：
  - `_initialize_base_data()`: 初始化规则和基础设定
  - `_ensure_player_character()`: 确保默认玩家角色存在（向后兼容）

#### 2.2 新增开局流程
- `start_game(name, identity, initial_location, public_background, secret)`:
  - 先尝试按名字查找已有角色
  - 若存在：绑定该角色，同步玩家位置到角色当前位置
  - 若不存在：创建新角色，设置公开背景和秘密信息
  - 返回模式（existing/created）、角色ID、姓名和位置

#### 2.3 动态玩家角色支持
- `_get_present_npcs()`: 使用 `get_player_character_id()` 排除玩家角色
- `_format_state_layer()`: 动态获取玩家角色信息
- `process_turn()`: 使用动态玩家ID构建可见角色列表

### 3. API层 (api/routes.py)

#### 3.1 新增数据模型
- `StartGameRequest`: 开局请求模型
  - `name`: 角色姓名（必填）
  - `identity`: 角色身份（必填）
  - `initial_location`: 初始位置（必填）
  - `public_background`: 公开背景（必填）
  - `secret`: 秘密信息（可选）

- `StartGameResponse`: 开局响应模型
  - `mode`: existing 或 created
  - `player_char_id`: 玩家角色ID
  - `player_name`: 玩家角色姓名
  - `current_location`: 当前位置

#### 3.2 新增API端点
- `POST /game/start`: 开局接口
  - 接收角色信息
  - 调用引擎的 `start_game` 方法
  - 返回绑定/创建结果

#### 3.3 保护现有端点
- `POST /turn`: 增加开局检查
- `POST /turn/stream`: 增加开局检查
- 若未完成开局（player_char_id为默认值且无默认角色），返回400错误

### 4. 初始化脚本 (scripts/init_novel_data.py)
- 无需修改，保持现有导入行为
- 名字检索兼容导入数据格式
- 缺省 `player_char_id` 时按 `role_player` 回退

## 功能特性

### 4.1 角色绑定逻辑
- 精确匹配角色名（支持空格归一化）
- 绑定已有角色时，玩家位置同步到角色当前位置
- 创建新角色时，生成稳定的char_id（基于名字的slugify）

### 4.2 NPC排除机制
- 玩家控制的角色不会出现在 `_get_present_npcs()` 返回的列表中
- 确保玩家角色不会被系统当作NPC再次出场

### 4.3 向后兼容
- 数据库schema扩展使用默认值，不影响现有数据
- 未调用 `/game/start` 时，系统仍可使用默认玩家角色运行
- 初始化脚本无需修改，保持现有导入行为

### 4.4 错误处理
- `/turn` 和 `/turn/stream` 端点增加开局检查
- 未完成开局时返回明确的错误提示

## 测试场景

### 场景A：绑定已有角色
- 输入已有角色名（如"莉亚"）
- 确认绑定成功（mode=existing）
- 确认该角色不再进入 present_npcs

### 场景B：创建新角色
- 输入新角色名（如"艾瑞克"）
- 确认创建成功（mode=created）
- 确认公开信息和秘密已保存

### 场景C：NPC排除
- 开局后连续多回合
- 确认玩家角色始终由玩家控制
- 确认玩家角色不会被系统当作NPC再次出场

### 场景D：向后兼容
- 旧存档无 `player_char_id` 时可正常运行
- 回退逻辑生效，使用默认 `role_player`

## API使用示例

### 开局（创建新角色）
```bash
POST /game/start
Content-Type: application/json

{
  "name": "艾瑞克",
  "identity": "冒险者",
  "initial_location": "start_village",
  "public_background": "一名来自北方的年轻冒险者",
  "secret": "他的家族与古代遗迹有神秘联系"
}
```

响应：
```json
{
  "mode": "created",
  "player_char_id": "艾瑞克",
  "player_name": "艾瑞克",
  "current_location": "start_village"
}
```

### 开局（绑定已有角色）
```bash
POST /game/start
Content-Type: application/json

{
  "name": "莉亚",
  "identity": "冷静的向导",
  "initial_location": "town_square",
  "public_background": "她是城镇的向导",
  "secret": "她其实是古代魔法师的后裔"
}
```

响应：
```json
{
  "mode": "existing",
  "player_char_id": "lia",
  "player_name": "莉亚",
  "current_location": "town_square"
}
```

### 进行游戏回合
```bash
POST /turn
Content-Type: application/json

{
  "action": "我观察四周，寻找莉亚的踪迹",
  "manual_time_advance": 0
}
```

## 文件变更清单

1. **database/sqlite_db.py**
   - 扩展 Game_State 表结构
   - 新增角色查询和玩家角色管理方法

2. **engine.py**
   - 重构初始化逻辑
   - 新增 `start_game` 方法
   - 动态化玩家角色ID使用

3. **api/routes.py**
   - 新增开局请求/响应模型
   - 新增 `/game/start` 端点
   - 增加现有端点的开局检查

4. **scripts/init_novel_data.py**
   - 无需修改（保持兼容）

## 验证状态

✅ 数据库schema扩展完成
✅ 角色查询方法实现完成
✅ 开局流程实现完成
✅ 动态玩家角色支持完成
✅ API端点实现完成
✅ 保护机制实现完成
✅ 向后兼容性验证完成
✅ NPC排除机制验证完成

## 注意事项

1. 角色名匹配使用精确匹配，支持空格归一化
2. 新角色的 char_id 基于名字生成，确保稳定性
3. 秘密信息存储在 `known_info` 中，仅用于系统状态，不直接对外泄露
4. 未完成开局时，系统仍可使用默认玩家角色运行（向后兼容）
5. 所有改动保持现有代码风格和架构模式