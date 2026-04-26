import json
from typing import AsyncGenerator

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from engine import InteractiveNovelEngine

router = APIRouter()
engine = InteractiveNovelEngine()


class TurnRequest(BaseModel):
    action: str = Field(..., min_length=1, description="玩家行动文本，移动可用 /move 地点")
    manual_time_advance: int = Field(0, ge=0, le=6)


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/turn")
def play_turn(req: TurnRequest) -> dict:
    return engine.process_turn(req.action, req.manual_time_advance)


@router.post("/turn/stream")
async def play_turn_stream(req: TurnRequest) -> StreamingResponse:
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
<head><meta charset="utf-8"><title>互动小说Demo</title></head>
<body style="font-family: sans-serif; max-width: 900px; margin: 20px auto;">
  <h2>可互动小说 Demo</h2>
  <p>输入行动，移动示例：<code>/move town_square</code></p>
  <input id="action" style="width: 70%;" value="我观察四周，寻找莉亚的踪迹" />
  <button onclick="run()">发送</button>
  <pre id="out" style="white-space: pre-wrap; border: 1px solid #ccc; padding: 12px; min-height: 240px;"></pre>
  <script>
    async function run() {
      const out = document.getElementById("out");
      out.textContent = "";
      const action = document.getElementById("action").value;
      const res = await fetch("/turn/stream", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({action, manual_time_advance: 0})
      });
      const reader = res.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        buf += decoder.decode(value, {stream: true});
        const parts = buf.split("\\n\\n");
        buf = parts.pop();
        for (const p of parts) {
          if (!p.startsWith("data: ")) continue;
          const payload = p.slice(6);
          if (payload === "[DONE]") continue;
          const json = JSON.parse(payload);
          if (json.type === "chunk") out.textContent += json.text;
          if (json.type === "choices") out.textContent += "\\n\\n可选行动: " + json.choices.join(" / ");
          if (json.type === "state") out.textContent += "\\n\\n状态: " + JSON.stringify(json.state, null, 2);
        }
      }
    }
  </script>
</body>
</html>
""".strip()
