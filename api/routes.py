import json
from typing import AsyncGenerator

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from engine import InteractiveNovelEngine

router = APIRouter()
engine = InteractiveNovelEngine()


class TurnRequest(BaseModel):
    action: str = Field(..., min_length=1, description="玩家行动文本，移动可用 /move 地点")
    manual_time_advance: int = Field(0, ge=0, le=6)


class StartGameRequest(BaseModel):
    name: str = Field(..., min_length=1, description="角色姓名")
    identity: str = Field(..., min_length=1, description="角色身份")
    initial_location: str = Field(..., min_length=1, description="初始位置")
    public_background: str = Field(..., min_length=1, description="公开背景")
    secret: str = Field("", description="秘密信息")


class StartGameResponse(BaseModel):
    mode: str = Field(..., description="existing 或 created")
    player_char_id: str = Field(..., description="玩家角色ID")
    player_name: str = Field(..., description="玩家角色姓名")
    current_location: str = Field(..., description="当前位置")


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/game/status")
def get_game_status() -> dict:
    player_char_id = engine.sqlite.get_player_character_id()
    if player_char_id == "role_player":
        char = engine.sqlite.get_character("role_player")
        if not char:
            return {"has_save": False, "player_char_id": None, "player_name": None, "current_location": None}
    char = engine.sqlite.get_character(player_char_id)
    if char:
        location_id = engine.sqlite.get_game_state_value("current_location_id", "start_village")
        return {
            "has_save": True,
            "player_char_id": player_char_id,
            "player_name": char.get("name", "未知"),
            "current_location": location_id
        }
    return {"has_save": False, "player_char_id": None, "player_name": None, "current_location": None}


@router.get("/game/history")
def get_game_history(limit: int = 10) -> dict:
    turns = engine.sqlite.get_recent_turns(limit)
    history = []
    for turn in turns:
        history.append({
            "role": turn.role,
            "content": turn.content,
            "action_type": turn.action_type
        })
    return {"history": history}


@router.post("/game/start", response_model=StartGameResponse)
def start_game(req: StartGameRequest) -> dict:
    result = engine.start_game(
        name=req.name,
        identity=req.identity,
        initial_location=req.initial_location,
        public_background=req.public_background,
        secret=req.secret
    )
    return result


@router.post("/turn")
def play_turn(req: TurnRequest) -> dict:
    player_char_id = engine.sqlite.get_player_character_id()
    if player_char_id == "role_player" and not engine.sqlite.get_character("role_player"):
        raise HTTPException(
            status_code=400,
            detail="请先调用 /game/start 接口选择或创建角色"
        )
    return engine.process_turn(req.action, req.manual_time_advance)


@router.post("/turn/stream")
async def play_turn_stream(req: TurnRequest) -> StreamingResponse:
    player_char_id = engine.sqlite.get_player_character_id()
    if player_char_id == "role_player" and not engine.sqlite.get_character("role_player"):
        raise HTTPException(
            status_code=400,
            detail="请先调用 /game/start 接口选择或创建角色"
        )
    
    async def event_stream() -> AsyncGenerator[str, None]:
        result = engine.process_turn(req.action, req.manual_time_advance)
        for chunk in engine.llm.stream_text(result["final_story"]):
            yield f"data: {json.dumps({'type': 'chunk', 'text': chunk}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'choices', 'choices': result['choices']}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'state', 'state': result['game_state']}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/", response_class=HTMLResponse)
def demo_page() -> str:
    return """
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>可互动小说 - 开局选角</title>
  <style>
    * { box-sizing: border-box; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 900px; margin: 0 auto; padding: 20px; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; }
    .panel { background: white; border-radius: 12px; padding: 30px; margin-bottom: 20px; box-shadow: 0 8px 32px rgba(0,0,0,0.15); }
    h1 { color: #333; margin-top: 0; font-size: 2em; text-align: center; }
    h2 { color: #555; font-size: 1.3em; margin-bottom: 15px; }
    label { display: block; margin-bottom: 5px; font-weight: 500; color: #444; }
    input, textarea { width: 100%; padding: 12px; border: 1px solid #ddd; border-radius: 6px; margin-bottom: 15px; font-size: 14px; transition: border-color 0.2s; }
    input:focus, textarea:focus { outline: none; border-color: #4a90d9; }
    textarea { resize: vertical; min-height: 80px; }
    button { background: linear-gradient(135deg, #4a90d9 0%, #3a7fc9 100%); color: white; border: none; padding: 14px 32px; border-radius: 8px; cursor: pointer; font-size: 16px; transition: all 0.2s; font-weight: 500; }
    button:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(74, 144, 217, 0.4); }
    button:disabled { background: #ccc; cursor: not-allowed; transform: none; box-shadow: none; }
    button.secondary { background: #f0f0f0; color: #333; }
    button.secondary:hover { background: #e0e0e0; box-shadow: 0 4px 12px rgba(0,0,0,0.1); }
    button.menu-btn { width: 100%; padding: 20px; font-size: 1.2em; margin-bottom: 15px; }
    #menuArea { display: none; }
    #startArea { display: none; }
    #gameArea { display: none; }
    #dialogHistory { max-height: 400px; overflow-y: auto; white-space: pre-wrap; padding: 15px; background: #f9f9f9; border-radius: 8px; border: 1px solid #eee; }
    #dialogHistory::-webkit-scrollbar { width: 6px; }
    #dialogHistory::-webkit-scrollbar-track { background: #f1f1f1; border-radius: 3px; }
    #dialogHistory::-webkit-scrollbar-thumb { background: #ccc; border-radius: 3px; }
    #dialogHistory::-webkit-scrollbar-thumb:hover { background: #999; }
    .dialog-entry { margin-bottom: 12px; padding-bottom: 12px; border-bottom: 1px solid #eee; }
    .dialog-entry:last-child { border-bottom: none; margin-bottom: 0; padding-bottom: 0; }
    .dialog-player { color: #4a90d9; font-weight: 500; }
    .dialog-npc { color: #856404; font-weight: 500; }
    .dialog-narrator { color: #333; }
    #choices { margin-top: 15px; }
    .choice-btn { background: #f8f9fa; color: #333; border: 1px solid #ddd; padding: 12px 20px; margin-right: 10px; margin-bottom: 10px; border-radius: 6px; cursor: pointer; font-size: 14px; transition: all 0.2s; }
    .choice-btn:hover { background: #e8f4fd; border-color: #4a90d9; }
    .status-bar { background: #e8f4fd; padding: 12px 15px; border-radius: 6px; margin-bottom: 15px; font-size: 13px; color: #336699; display: flex; justify-content: space-between; }
    .mode-badge { display: inline-block; padding: 4px 12px; border-radius: 12px; font-size: 12px; font-weight: bold; }
    .mode-existing { background: #d4edda; color: #155724; }
    .mode-created { background: #fff3cd; color: #856404; }
    .section { margin-bottom: 20px; }
    .section-title { font-weight: 600; color: #333; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 2px solid #4a90d9; }
    .info-box { background: #f8f9fa; padding: 14px; border-radius: 6px; border-left: 4px solid #4a90d9; font-size: 13px; color: #666; }
    .save-info { background: #d4edda; padding: 12px; border-radius: 6px; margin-bottom: 20px; color: #155724; font-size: 14px; }
    .menu-title { text-align: center; margin-bottom: 30px; }
    .menu-subtitle { text-align: center; color: #666; margin-bottom: 30px; font-size: 14px; }
  </style>
</head>
<body>
  <!-- 开始菜单 -->
  <div id="menuArea" class="panel">
    <h1 class="menu-title">📖 可互动小说</h1>
    <p class="menu-subtitle">选择您的游戏方式</p>
    
    <button class="menu-btn" onclick="newGame()">🎮 新游戏</button>
    <button class="menu-btn secondary" id="continueBtn" onclick="continueGame()" disabled>📜 继续游戏</button>
    
    <div id="saveInfo" class="save-info" style="display: none;">
      <strong>存档信息：</strong><span id="saveDetails"></span>
    </div>
  </div>

  <!-- 角色创建区域 -->
  <div id="startArea" class="panel">
    <button onclick="backToMenu()" style="background: #999; margin-bottom: 20px;">← 返回主菜单</button>
    
    <h1>🎭 创建角色</h1>
    <p class="info-box">输入角色姓名，如果数据库中存在同名角色将直接绑定，否则将创建新角色。</p>
    
    <div class="section">
      <div class="section-title">基本信息</div>
      <label>角色姓名 *</label>
      <input id="charName" placeholder="输入角色姓名，如：莉亚、艾瑞克" />
      
      <label>角色身份 *</label>
      <input id="charIdentity" placeholder="如：冒险者、学者、商人" />
      
      <label>初始位置 *</label>
      <input id="charLocation" placeholder="如：start_village、town_square" />
    </div>
    
    <div class="section">
      <div class="section-title">背景设定</div>
      <label>公开背景 *</label>
      <textarea id="charBackground" placeholder="其他角色和玩家都知道的背景故事"></textarea>
      
      <label>秘密（可选）</label>
      <textarea id="charSecret" placeholder="只有系统知道的秘密，不会直接对外泄露"></textarea>
    </div>
    
    <button onclick="startGame()">开始游戏</button>
    <div id="startResult" style="margin-top: 15px;"></div>
  </div>

  <!-- 游戏主界面 -->
  <div id="gameArea" class="panel">
    <div class="status-bar">
      <span id="playerInfo">玩家：未知</span>
      <span id="locationInfo">位置：未知</span>
      <button onclick="backToMenu()" style="background: #999; padding: 6px 12px; font-size: 12px;">返回主菜单</button>
    </div>
    
    <h2>📖 剧情</h2>
    <div id="dialogHistory"></div>
    
    <div id="choices"></div>
    
    <div style="margin-top: 20px;">
      <input id="actionInput" style="width: 70%;" placeholder="输入你的行动..." />
      <button onclick="sendAction()">发送</button>
    </div>
  </div>

  <script>
    let playerCharId = null;
    let playerName = null;
    let dialogHistory = [];
    const MAX_HISTORY = 10;
    
    async function checkSaveStatus() {
      const res = await fetch('/game/status');
      const status = await res.json();
      
      const continueBtn = document.getElementById('continueBtn');
      const saveInfo = document.getElementById('saveInfo');
      const saveDetails = document.getElementById('saveDetails');
      
      if (status.has_save) {
        continueBtn.disabled = false;
        saveInfo.style.display = 'block';
        saveDetails.textContent = `角色：${status.player_name}，位置：${status.current_location}`;
      } else {
        continueBtn.disabled = true;
        saveInfo.style.display = 'none';
      }
    }
    
    function showMenu() {
      document.getElementById('menuArea').style.display = 'block';
      document.getElementById('startArea').style.display = 'none';
      document.getElementById('gameArea').style.display = 'none';
      checkSaveStatus();
    }
    
    function newGame() {
      document.getElementById('menuArea').style.display = 'none';
      document.getElementById('startArea').style.display = 'block';
      document.getElementById('gameArea').style.display = 'none';
      document.getElementById('startResult').innerHTML = '';
      document.getElementById('charName').value = '';
      document.getElementById('charIdentity').value = '';
      document.getElementById('charLocation').value = '';
      document.getElementById('charBackground').value = '';
      document.getElementById('charSecret').value = '';
    }
    
    function backToMenu() {
      playerCharId = null;
      playerName = null;
      dialogHistory = [];
      showMenu();
    }
    
    async function continueGame() {
      const res = await fetch('/game/status');
      const status = await res.json();
      
      if (!status.has_save) {
        alert('没有找到存档');
        return;
      }
      
      playerCharId = status.player_char_id;
      playerName = status.player_name;
      
      document.getElementById('menuArea').style.display = 'none';
      document.getElementById('startArea').style.display = 'none';
      document.getElementById('gameArea').style.display = 'block';
      document.getElementById('playerInfo').textContent = '玩家：' + playerName;
      document.getElementById('locationInfo').textContent = '位置：' + status.current_location;
      document.getElementById('choices').innerHTML = '';
      
      await loadHistory();
    }
    
    async function loadHistory() {
      const res = await fetch('/game/history?limit=' + MAX_HISTORY);
      const result = await res.json();
      
      dialogHistory = [];
      result.history.forEach(item => {
        let type = 'narrator';
        let speaker = '';
        
        if (item.action_type === 'player_action') {
          type = 'player';
          speaker = playerName;
        } else if (item.action_type === 'dialogue') {
          type = 'npc';
          speaker = item.role;
        } else {
          type = 'narrator';
        }
        
        addDialogEntry(type, speaker, item.content);
      });
      
      if (dialogHistory.length === 0) {
        await sendAction('我观察四周');
      }
    }
    
    async function startGame() {
      const name = document.getElementById('charName').value.trim();
      const identity = document.getElementById('charIdentity').value.trim();
      const location = document.getElementById('charLocation').value.trim();
      const background = document.getElementById('charBackground').value.trim();
      const secret = document.getElementById('charSecret').value.trim();
      
      if (!name || !identity || !location || !background) {
        alert('请填写所有必填项（姓名、身份、位置、公开背景）');
        return;
      }
      
      const res = await fetch('/game/start', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name, identity, initial_location: location, public_background: background, secret})
      });
      
      if (!res.ok) {
        alert('开局失败：' + (await res.text()));
        return;
      }
      
      const result = await res.json();
      playerCharId = result.player_char_id;
      playerName = result.player_name;
      dialogHistory = [];
      
      document.getElementById('startResult').innerHTML = 
        '<p>开局成功！<span class="mode-badge mode-' + result.mode + '">' + (result.mode === 'existing' ? '绑定已有角色' : '创建新角色') + '</span></p>' +
        '<p>角色ID: ' + result.player_char_id + '</p>' +
        '<p>角色姓名: ' + result.player_name + '</p>' +
        '<p>当前位置: ' + result.current_location + '</p>';
      
      document.getElementById('startArea').style.display = 'none';
      document.getElementById('gameArea').style.display = 'block';
      document.getElementById('playerInfo').textContent = '玩家：' + playerName;
      document.getElementById('locationInfo').textContent = '位置：' + result.current_location;
      document.getElementById('dialogHistory').innerHTML = '';
      document.getElementById('choices').innerHTML = '';
      
      await sendAction('我观察四周');
    }
    
    function addDialogEntry(type, speaker, text) {
      dialogHistory.push({ type, speaker, text });
      if (dialogHistory.length > MAX_HISTORY) {
        dialogHistory.shift();
      }
      updateDialogHistory();
    }
    
    function updateDialogHistory() {
      const container = document.getElementById('dialogHistory');
      container.innerHTML = dialogHistory.map(entry => {
        const className = entry.type === 'player' ? 'dialog-player' : entry.type === 'npc' ? 'dialog-npc' : 'dialog-narrator';
        const speakerText = entry.speaker ? `<strong>${entry.speaker}：</strong>` : '';
        return `<div class="dialog-entry"><span class="${className}">${speakerText}${entry.text}</span></div>`;
      }).join('');
      container.scrollTop = container.scrollHeight;
    }
    
    async function sendAction(action = null) {
      const input = document.getElementById('actionInput');
      const choicesDiv = document.getElementById('choices');
      
      const userAction = action || input.value.trim();
      if (!userAction) return;
      
      if (!action) input.value = '';
      
      addDialogEntry('player', playerName, userAction);
      choicesDiv.innerHTML = '';
      
      const res = await fetch('/turn/stream', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: userAction, manual_time_advance: 0})
      });
      
      if (!res.ok) {
        const error = await res.json();
        addDialogEntry('narrator', '', '错误：' + (error.detail || '未知错误'));
        return;
      }
      
      let storyText = '';
      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        buf += decoder.decode(value, {stream: true});
        const parts = buf.split('\\n\\n');
        buf = parts.pop();
        
        for (const p of parts) {
          if (!p.startsWith('data: ')) continue;
          const payload = p.slice(6);
          if (payload === '[DONE]') continue;
          
          try {
            const json = JSON.parse(payload);
            if (json.type === 'chunk') {
              storyText += json.text;
            }
            if (json.type === 'choices') {
              addDialogEntry('narrator', '', storyText);
              choicesDiv.innerHTML = '<h3>可选行动：</h3>';
              json.choices.forEach((choice, i) => {
                const btn = document.createElement('button');
                btn.className = 'choice-btn';
                btn.textContent = (i + 1) + '. ' + choice;
                btn.onclick = () => sendAction(choice);
                choicesDiv.appendChild(btn);
              });
            }
            if (json.type === 'state') {
              document.getElementById('locationInfo').textContent = '位置：' + json.state.player_location;
            }
          } catch (e) {
            console.error('解析错误:', e);
          }
        }
      }
    }
    
    document.getElementById('actionInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') sendAction();
    });
    
    showMenu();
  </script>
</body>
</html>
""".strip()
