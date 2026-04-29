import json
import re
import urllib.error
import urllib.request
from typing import Dict, Generator, List, Optional


class LLMCaller:
    DEFAULT_MAX_TOKENS = 20480
    MIN_ALLOWED_MAX = 5000
    MAX_ALLOWED_MAX = 81920
    
    def __init__(self, api_key: str = "", model_name: str = "deepseek-chat") -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = "https://api.deepseek.com/chat/completions"
        self.first_pass_mode = "unknown"
        self.second_pass_mode = "unknown"
        self.single_pass_mode = "unknown"
        self.last_error = ""
        self.stream_mode = "unknown"  # 新增：跟踪流式模式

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

    def _generate_narrative(self, user_action: str, target_words: int) -> str:
        """
        根据目标字数动态生成叙事文本
        :param user_action: 用户行动
        :param target_words: 目标字数
        :return: 生成的叙事文本
        """
        base_story = f"你尝试执行行动：{user_action}。"
        
        # 构建模块库
        atmosphere_modules = [
            "周围的空气似乎微微颤动了一下，远处传来几声模糊的声响。",
            "一阵轻柔的风从东边吹来，带着一丝湿润的气息。",
            "阳光穿透云层，在地面上投射出奇异的光影。",
            "空气中弥漫着淡淡的草木清香，让人心神宁静。",
            "远处的山峦在薄雾中若隐若现，仿佛披上了一层神秘的面纱。",
            "地面上散落着几片枯叶，暗示着季节的更迭。",
            "不远处的小溪潺潺流淌，水面上映照着天空的云彩。",
            "偶尔有几片落叶飘落，激起一圈圈涟漪，打破了水面的平静。",
        ]
        
        character_modules = [
            "你注意到不远处的一棵古老橡树下，坐着一位白发苍苍的老者。",
            "他似乎正在闭目养神，但眼角的余光却时不时地瞟向你这边。",
            "在老者身边，放着一个古朴的木箱，上面刻满了奇怪的符文。",
            "木箱散发着淡淡的蓝色光芒，让人忍不住想要一探究竟。",
            "一只松鼠抱着松果，站在树枝上，用那双黑亮的眼睛紧紧盯着你。",
            "周围的小动物们似乎也察觉到了异常，纷纷停下了手中的活动。",
            "远处传来隐隐约约的钟声，声音悠扬而古老。",
        ]
        
        magic_modules = [
            "你感觉到一股微弱的魔力在空气中流动。",
            "似乎有什么古老的力量被你的行动所唤醒。",
            "你低头看向自己的双手，惊讶地发现它们正在微微发光。",
            "一股温暖的能量从指尖流出，融入周围的环境之中。",
            "地面上的花草开始以肉眼可见的速度生长。",
            "枯萎的枝条重新焕发生机，绽放出绚丽的花朵。",
            "周围的树木开始发出沙沙的声响，仿佛在低语着古老的咒语。",
            "树叶间闪烁着点点灵光，如同无数星辰在夜空中闪耀。",
        ]
        
        choice_modules = [
            "\n\nA. 继续观察周围的变化",
            "\nB. 主动前去查看附近的异常",
            "\nC. 收集线索仔细研究",
        ]
        
        # 计算需要的模块数量
        # 每个模块大约 20-30 字，选项约 15 字/个
        words_used = len(base_story)
        remaining_words = target_words - words_used - 60  # 预留选项空间
        
        story = base_story + "\n\n"
        
        # 根据目标字数选择模块
        all_modules = atmosphere_modules + character_modules + magic_modules
        module_index = 0
        
        while remaining_words > 0 and module_index < len(all_modules):
            module = all_modules[module_index % len(all_modules)]
            module_words = len(module)
            
            if module_words <= remaining_words:
                story += module
                remaining_words -= module_words
                if module_index % 3 == 2:  # 每3个模块加一个换行
                    story += "\n\n"
            else:
                break
            
            module_index += 1
        
        # 添加选项
        story += "".join(choice_modules)
        
        return story
    
    def _mock_single_pass(self, user_action: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> Dict[str, object]:
        # 注意：中文语境下，1 token ≈ 1.5-2 个中文字符
        # 根据 max_tokens 计算目标字数（预留 200 token 给 JSON 结构）
        available_tokens = max_tokens - 200
        
        # 根据实际 tokens 计算目标字数（不再硬限制）
        # 1 token ≈ 1.5 中文字符
        target_words = int(available_tokens * 1.5)
        
        # 设置合理的上下限
        target_words = max(target_words, 500)   # 最少500字
        target_words = min(target_words, 10000)  # 最多10000字
        
        story = self._generate_narrative(user_action, target_words)
        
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

    def _chat_json(self, prompt: str, temperature: float = 0.6, max_tokens: int = DEFAULT_MAX_TOKENS) -> Optional[Dict[str, object]]:
        # 验证 max_tokens 在允许范围内
        max_tokens = max(self.MIN_ALLOWED_MAX, min(max_tokens, self.MAX_ALLOWED_MAX))
        
        if not self.api_key:
            self.last_error = "DEEPSEEK_API_KEY 未配置"
            return None
        payload = {
            "model": self.model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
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

    def call_single_pass(self, prompt: str, user_action: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> Dict[str, object]:
        resp = self._chat_json(prompt, temperature=0.7, max_tokens=max_tokens)
        if resp and "final_story" in resp and "choices" in resp:
            self.single_pass_mode = "real"
            return resp
        self.single_pass_mode = "mock"
        return self._mock_single_pass(user_action, max_tokens=max_tokens)
    
    def _chat_stream(self, prompt: str, temperature: float = 0.6, max_tokens: int = DEFAULT_MAX_TOKENS) -> Generator[str, None, None]:
        """
        真正的流式API调用，使用官方推荐的 openai 库对接 DeepSeek
        """
        max_tokens = max(self.MIN_ALLOWED_MAX, min(max_tokens, self.MAX_ALLOWED_MAX))
        
        if not self.api_key:
            # 如果没有API key，使用mock流式输出
            self.stream_mode = "mock"
            result = self._mock_single_pass(prompt, max_tokens)
            if result and "final_story" in result:
                for char in result["final_story"]:
                    yield char
                # 添加特殊标记表示故事结束
                yield "\n\n```json"
                # 输出JSON部分
                json_data = {
                    "choices": result.get("choices", []),
                    "state": {"player_location": "unknown"}
                }
                yield json.dumps(json_data, ensure_ascii=False) + "\n```"
            return
        
        # 使用 OpenAI 库对接 DeepSeek
        from openai import OpenAI
        
        self.stream_mode = "real"
        
        try:
            client = OpenAI(
                api_key=self.api_key,
                base_url="https://api.deepseek.com/v1"
            )
            
            stream = client.chat.completions.create(
                model=self.model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            
            for chunk in stream:
                if chunk.choices[0].delta.content is not None:
                    content = chunk.choices[0].delta.content
                    # 直接yield每个字符
                    for char in content:
                        yield char
            
        except Exception as e:
            self.last_error = f"流式请求失败: {e}"
            # 回退到mock模式
            self.stream_mode = "mock"
            result = self._mock_single_pass(prompt, max_tokens)
            if result and "final_story" in result:
                for char in result["final_story"]:
                    yield char
                yield "\n\n```json"
                json_data = {
                    "choices": result.get("choices", []),
                    "state": {"player_location": "unknown"}
                }
                yield json.dumps(json_data, ensure_ascii=False) + "\n```"
    
    def stream_single_pass(self, prompt: str, user_action: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> Generator[Dict[str, object], None, None]:
        """
        流式调用 LLM，逐字返回内容（避免超时，实现打字机效果）
        """
        # 获取完整结果
        result = self.call_single_pass(prompt, user_action, max_tokens)
        
        if result and "final_story" in result:
            story = result["final_story"]
            # 逐字输出剧情文本（chunk_size=1 实现逐字输出）
            for char in self.stream_text(story, chunk_size=1):
                yield {"type": "chunk", "text": char}
            
            # 输出选项
            if "choices" in result:
                yield {"type": "choices", "choices": result["choices"]}
            
            # 输出状态（如果有）
            if "game_state" in result:
                yield {"type": "state", "state": result["game_state"]}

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
    
    def stream_characters(self, text: str, delay_ms: int = 50) -> Generator[str, None, None]:
        """
        按字符流式输出文本，用于实现打字机效果
        
        :param text: 要输出的文本
        :param delay_ms: 每个字符之间的延迟（毫秒），默认 50ms（约 20 字/秒）
        :return: 生成器，每次 yield 一个字符
        """
        import time
        for char in text:
            yield char
            time.sleep(delay_ms / 1000)
    
    def stream_with_typewriter_effect(self, stream_generator: Generator[str, None, None], delay_ms: int = 50) -> Generator[str, None, None]:
        """
        将流式输出转换为打字机效果，每个字符之间有固定延迟
        
        :param stream_generator: 原始流式生成器
        :param delay_ms: 每个字符之间的延迟（毫秒），默认 50ms（约 20 字/秒）
        :return: 生成器，每次 yield 一个字符，带延迟
        """
        import time
        for chunk in stream_generator:
            for char in chunk:
                yield char
                time.sleep(delay_ms / 1000)





def safe_json_load(payload: str) -> Dict[str, object]:
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return {}
