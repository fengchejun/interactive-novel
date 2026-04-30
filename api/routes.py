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
    max_tokens: int = Field(2048, ge=500, le=4096, description="AI回复最大token数，控制回复长度")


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
            return {"has_save": False, "player_char_id": None, "player_name": None, "current_location": None, "current_month": None, "current_day": None, "time_of_day": None}
    char = engine.sqlite.get_character(player_char_id)
    if char:
        game_state = engine.sqlite.get_game_state()
        return {
            "has_save": True,
            "player_char_id": player_char_id,
            "player_name": char.get("name", "未知"),
            "current_location": game_state.get("player_location", "start_village"),
            "current_month": game_state.get("current_month", 1),
            "current_day": game_state.get("current_day", 1),
            "time_of_day": game_state.get("time_of_day", "morning")
        }
    return {"has_save": False, "player_char_id": None, "player_name": None, "current_location": None, "current_month": None, "current_day": None, "time_of_day": None}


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
    return engine.process_turn(req.action, req.manual_time_advance, req.max_tokens)


@router.post("/turn/stream")
def play_turn_stream(req: TurnRequest) -> StreamingResponse:
    player_char_id = engine.sqlite.get_player_character_id()
    if player_char_id == "role_player" and not engine.sqlite.get_character("role_player"):
        raise HTTPException(
            status_code=400,
            detail="请先调用 /game/start 接口选择或创建角色"
        )
    
    # 删掉了所有复杂的循环，直接把引擎的生成器传给 FastAPI！
    # 注意：这里不需要 async，FastAPI 会完美地在独立线程跑这个同步流
    return StreamingResponse(
        engine.process_turn_stream(req.action, req.manual_time_advance, req.max_tokens),
        media_type="text/event-stream"
    )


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
    .status-bar { background: #e8f4fd; padding: 12px 15px; border-radius: 6px; margin-bottom: 15px; font-size: 13px; color: #336699; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
    .mode-badge { display: inline-block; padding: 4px 12px; border-radius: 12px; font-size: 12px; font-weight: bold; }
    .mode-existing { background: #d4edda; color: #155724; }
    .mode-created { background: #fff3cd; color: #856404; }
    .section { margin-bottom: 20px; }
    .section-title { font-weight: 600; color: #333; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 2px solid #4a90d9; }
    .info-box { background: #f8f9fa; padding: 14px; border-radius: 6px; border-left: 4px solid #4a90d9; font-size: 13px; color: #666; }
    .save-info { background: #d4edda; padding: 12px; border-radius: 6px; margin-bottom: 20px; color: #155724; font-size: 14px; }
    .menu-title { text-align: center; margin-bottom: 30px; }
    .menu-subtitle { text-align: center; color: #666; margin-bottom: 30px; font-size: 14px; }
    .token-control { margin-top: 15px; padding: 15px; background: #f8f9fa; border-radius: 8px; }
    .token-control label { font-weight: 600; color: #333; margin-bottom: 10px; }
    .token-control input[type="range"] { width: 100%; margin: 10px 0; }
    .token-range-labels { display: flex; justify-content: space-between; font-size: 12px; color: #666; }
    .token-value { display: inline-block; background: #4a90d9; color: white; padding: 4px 12px; border-radius: 12px; font-size: 12px; font-weight: bold; }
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
      <span id="timeInfo">时间：第1月第1天 早晨</span>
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
    
    <div class="token-control">
      <label>📝 回复长度：<span id="tokenValue" class="token-value">2048</span> token</label>
      <input 
        type="range" 
        id="tokenSlider" 
        min="500" 
        max="4096" 
        value="2048" 
        step="128"
        oninput="updateTokenValue(this.value)"
      />
      <div class="token-range-labels">
        <span>简短 (500)</span>
        <span>标准 (2048)</span>
        <span>详细 (4096)</span>
      </div>
    </div>
  </div>

  <script>
    let playerCharId = null;
    let playerName = null;
    let dialogHistory = [];
    const MAX_HISTORY = 10;
    let maxTokens = 2048;
    
    // ========== 三机制架构 ==========
    // 1. 蓄水池（字符队列）- 全局数组，存储待渲染字符
    let charQueue = [];
    // 2. 展示文本 - 绑定到DOM上实际显示的完整文本
    let displayText = "";
    // 3. 消费者定时器引用
    let typewriterTimer = null;
    // 4. 标记是否正在接收流数据
    let isReceivingStream = false;
    // 5. 标记是否完成当前回合（收到[CHOICES]标记）
    let isTurnComplete = false;
    
    // 消费者（定时渲染层）- 每30ms执行一次
    function startConsumer() {
      if (typewriterTimer) return;
      typewriterTimer = setInterval(() => {
        if (charQueue.length > 0) {
          // 【自适应变速】如果积压过多，加快消费速度
          const takeCount = charQueue.length > 50 ? 3 : charQueue.length > 20 ? 2 : 1;
          
          for (let i = 0; i < takeCount && charQueue.length > 0; i++) {
            const char = charQueue.shift();
            displayText += char;
          }
          
          updateCurrentDialog(displayText);
          // 触发滚动条自动滚动到底部
          scrollToBottom();
        } else if (isTurnComplete && !isReceivingStream) {
          // 队列空且回合完成，清理定时器
          stopConsumer();
        }
      }, 30);
    }
    
    function stopConsumer() {
      if (typewriterTimer) {
        clearInterval(typewriterTimer);
        typewriterTimer = null;
      }
    }
    
    // 滚动到底部
    function scrollToBottom() {
      const container = document.getElementById('dialogHistory');
      container.scrollTop = container.scrollHeight;
    }
    
    // 生产者辅助函数 - 将字符串拆解为单字符并塞进队列
    function enqueueChars(text) {
      const chars = text.split('');
      charQueue.push(...chars);
      // 如果消费者未运行，启动它
      if (!typewriterTimer) {
        startConsumer();
      }
    }
    
    // 跳过动画 - 一键显示全部残余文字
    function skipAnimation() {
      if (charQueue.length > 0 || isReceivingStream) {
        displayText += charQueue.join('');
        charQueue = [];
        updateCurrentDialog(displayText);
        scrollToBottom();
      }
    }
    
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
      charQueue = [];
      displayText = "";
      isTurnComplete = false;
      isReceivingStream = false;
      stopConsumer();
      showMenu();
    }
    
    const TIME_SEGMENT_NAMES = {
      "morning": "早晨",
      "noon": "中午",
      "afternoon": "下午",
      "dusk": "黄昏",
      "night": "夜晚",
      "late_night": "深夜"
    };
    
    function formatTimeDisplay(month, day, timeOfDay) {
      const timeName = TIME_SEGMENT_NAMES[timeOfDay] || timeOfDay;
      return '第' + month + '月第' + day + '天 ' + timeName;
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
      document.getElementById('timeInfo').textContent = '时间：' + formatTimeDisplay(status.current_month, status.current_day, status.time_of_day);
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
      
      const statusRes = await fetch('/game/status');
      const status = await statusRes.json();
      
      document.getElementById('startArea').style.display = 'none';
      document.getElementById('gameArea').style.display = 'block';
      document.getElementById('playerInfo').textContent = '玩家：' + playerName;
      document.getElementById('timeInfo').textContent = '时间：' + formatTimeDisplay(status.current_month, status.current_day, status.time_of_day);
      document.getElementById('locationInfo').textContent = '位置：' + status.current_location;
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
      
      // 重置状态
      charQueue = [];
      displayText = "";
      isReceivingStream = true;
      isTurnComplete = false;
      
      const res = await fetch('/turn/stream', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: userAction, manual_time_advance: 0, max_tokens: maxTokens})
      });
      
      if (!res.ok) {
        const error = await res.json();
        addDialogEntry('narrator', '', '错误：' + (error.detail || '未知错误'));
        isReceivingStream = false;
        return;
      }
      
      // 【关键】使用原生 fetch + getReader() 实现真正的流式读取
      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let lookaheadBuffer = "";  // 用于处理分隔符跨 chunk 的情况
      
      // 生产者（网络接收层）- 真正的流式读取
      while (true) {
        const {value, done} = await reader.read();
        if (done) {
          isReceivingStream = false;
          if (lookaheadBuffer) {
            enqueueChars(lookaheadBuffer);
          }
          break;
        }
        
        const chunkText = decoder.decode(value, {stream: true});
        const combinedText = lookaheadBuffer + chunkText;
        lookaheadBuffer = "";
        
        // 检测后端发送的 [CHOICES] 标记
        const choicesMarkerPos = combinedText.indexOf("[CHOICES]");
        
        if (choicesMarkerPos === -1) {
          // 没有找到标记，全部作为文字处理
          // 前瞻缓冲区扩大到 9，防止 "[CHOICES]" 被从中间切成两段
          if (combinedText.length >= 9) {
            const lastNine = combinedText.slice(-9);
            if (lastNine.includes("[")) {
              lookaheadBuffer = lastNine;
              enqueueChars(combinedText.slice(0, combinedText.length - 9));
            } else {
              enqueueChars(combinedText);
            }
          } else {
            lookaheadBuffer = combinedText;
          }
        } else {
          // 找到标记，前面的内容作为文字，后面的是选项JSON
          if (choicesMarkerPos > 0) {
            enqueueChars(combinedText.slice(0, choicesMarkerPos));
          }
          // 解析选项
          const choicesJson = combinedText.slice(choicesMarkerPos + 9);
          try {
            const choices = JSON.parse(choicesJson);
            isTurnComplete = true;
            // 等待队列清空后显示选项
            waitForQueueEmpty().then(async () => {
              addDialogEntry('narrator', '', displayText);
              const currentDiv = document.getElementById('currentDialog');
              if (currentDiv) currentDiv.innerHTML = '';
              
              const statusRes = await fetch('/game/status');
              const status = await statusRes.json();
              document.getElementById('timeInfo').textContent = '时间：' + formatTimeDisplay(status.current_month, status.current_day, status.time_of_day);
              document.getElementById('locationInfo').textContent = '位置：' + status.current_location;
              
              const choicesDiv = document.getElementById('choices');
              if (choices && choices.length > 0) {
                choicesDiv.innerHTML = '<h3>可选行动：</h3>';
                choices.forEach((choice, i) => {
                  const btn = document.createElement('button');
                  btn.className = 'choice-btn';
                  btn.textContent = (i + 1) + '. ' + choice;
                  btn.onclick = () => sendAction(choice);
                  choicesDiv.appendChild(btn);
                });
              }
            });
          } catch (e) {
            console.error('解析选项失败:', e);
          }
        }
      }
    }
    
    // 等待字符队列清空
    async function waitForQueueEmpty() {
      return new Promise((resolve) => {
        const checkQueue = () => {
          if (charQueue.length === 0) {
            resolve();
          } else {
            setTimeout(checkQueue, 50);
          }
        };
        checkQueue();
      });
    }
    
    function updateCurrentDialog(text) {
      const container = document.getElementById('dialogHistory');
      let currentDiv = document.getElementById('currentDialog');
      if (!currentDiv) {
        currentDiv = document.createElement('div');
        currentDiv.id = 'currentDialog';
        currentDiv.className = 'dialog-entry';
        container.appendChild(currentDiv);
      }
      currentDiv.innerHTML = '<span class="dialog-narrator">' + text + '</span>';
      container.scrollTop = container.scrollHeight;
    }
    
    document.getElementById('actionInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') sendAction();
    });
    
    function updateTokenValue(value) {
      maxTokens = parseInt(value);
      document.getElementById('tokenValue').textContent = maxTokens;
    }
    
    // 【交互优化】点击屏幕跳过动画，一键显示全部残余文字
    document.addEventListener('click', (e) => {
      // 排除按钮和输入框的点击
      const target = e.target;
      if (target.tagName !== 'BUTTON' && target.tagName !== 'INPUT' && target.tagName !== 'TEXTAREA') {
        skipAnimation();
      }
    });
    
    // 确保 DOM 加载完成后再执行初始化
    document.addEventListener('DOMContentLoaded', () => {
      showMenu();
    });
  </script>
</body>
</html>
""".strip()
