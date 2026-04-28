import json
import re
import urllib.error
import urllib.request
from typing import Dict, Generator, List, Optional


class LLMCaller:
    def __init__(self, api_key: str = "", model_name: str = "deepseek-chat") -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = "https://api.deepseek.com/chat/completions"
        self.first_pass_mode = "unknown"
        self.second_pass_mode = "unknown"
        self.single_pass_mode = "unknown"
        self.last_error = ""

    def _mock_first_pass(self, user_action: str) -> Dict[str, object]:
        return {
            "draft_story": f"你尝试执行行动：{user_action}。周围环境开始出现与该行动相关的变化。",
            "retrieval_keywords": ["地点", "相关角色", "当前事件"],
        }

    def _mock_second_pass(self, draft_story: str, retrieved_context: str) -> Dict[str, object]:
        final_story = (
            f"{draft_story}\n\n结合补充设定后，你注意到：{retrieved_context[:220]}"
            "\n剧情继续推进，你需要做出新的选择。"
        )
        return {
            "final_story": final_story,
            "choices": ["继续观察", "主动交涉", "立即移动到新地点"],
            "time_delta": {"advance_segments": 0, "reason": "默认不推进时间"},
            "location_delta": {"new_location": "", "reason": ""},
            "state_delta": {"changed_characters": []},
        }

    def _mock_single_pass(self, user_action: str) -> Dict[str, object]:
        story = (
            f"你尝试执行行动：{user_action}。\n"
            "周围环境出现与该行动相关的细微变化，但还不足以改变关键状态。\n"
            "A. 继续观察\nB. 主动交涉\nC. 立即移动到相邻地点"
        )
        return {
            "final_story": story,
            "choices": ["继续观察", "主动交涉", "立即移动到相邻地点"],
            "time_delta": {"advance_segments": 0, "reason": ""},
            "location_delta": {"new_location": "", "reason": ""},
            "state_delta": {
                "changed_characters": [],
                "unlocked_settings": [],
                "inventory_delta": [],
            },
            "validation_flags": {"world_constraint_ok": True, "info_isolation_ok": True, "format_ok": True},
        }

    def _extract_json_object(self, text: str) -> Optional[Dict[str, object]]:
        if not text:
            return None
        direct = safe_json_load(text)
        if direct:
            return direct

        # 从模型文本中提取首个 JSON 对象，兼容 markdown fenced block 输出。
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        return safe_json_load(match.group(0)) or None

    def _chat_json(self, prompt: str, temperature: float = 0.6) -> Optional[Dict[str, object]]:
        if not self.api_key:
            self.last_error = "DEEPSEEK_API_KEY 未配置"
            return None
        payload = {
            "model": self.model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url=self.base_url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read().decode("utf-8")
        except (urllib.error.URLError, urllib.error.HTTPError) as e:
            self.last_error = f"API 请求失败: {e}"
            return None

        parsed = safe_json_load(body)
        choices = parsed.get("choices", []) if isinstance(parsed, dict) else []
        if not choices:
            self.last_error = "API 返回中无 choices"
            return None
        content = choices[0].get("message", {}).get("content", "")
        extracted = self._extract_json_object(content)
        if not extracted:
            self.last_error = "模型返回无法解析为 JSON"
        return extracted

    def call_first_pass(self, prompt: str, user_action: str) -> Dict[str, object]:
        resp = self._chat_json(prompt, temperature=0.7)
        if resp and "draft_story" in resp and "retrieval_keywords" in resp:
            self.first_pass_mode = "real"
            return resp
        self.first_pass_mode = "mock"
        if not self.api_key:
            return self._mock_first_pass(user_action)
        return self._mock_first_pass(user_action)

    def call_second_pass(self, prompt: str, draft_story: str, retrieved_context: str) -> Dict[str, object]:
        resp = self._chat_json(prompt, temperature=0.7)
        if resp and "final_story" in resp and "choices" in resp:
            self.second_pass_mode = "real"
            return resp
        self.second_pass_mode = "mock"
        if not self.api_key:
            return self._mock_second_pass(draft_story, retrieved_context)
        return self._mock_second_pass(draft_story, retrieved_context)

    def call_single_pass(self, prompt: str, user_action: str) -> Dict[str, object]:
        resp = self._chat_json(prompt, temperature=0.7)
        if resp and "final_story" in resp and "choices" in resp:
            self.single_pass_mode = "real"
            return resp
        self.single_pass_mode = "mock"
        return self._mock_single_pass(user_action)

    def summarize_history(self, prompt: str, max_len: int = 150) -> str:
        resp = self._chat_json(
            f'{prompt}\n请以 JSON 输出：{{"summary":"..."}}, 且 summary 控制在 {max_len} 字内。',
            temperature=0.3,
        )
        if resp and isinstance(resp.get("summary"), str):
            return str(resp["summary"])[:max_len]
        text = prompt.replace("\n", " ")
        if len(text) <= max_len:
            return text
        return text[:max_len] + "..."

    def stream_text(self, text: str, chunk_size: int = 18) -> Generator[str, None, None]:
        for i in range(0, len(text), chunk_size):
            yield text[i : i + chunk_size]


def safe_json_load(payload: str) -> Dict[str, object]:
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return {}
