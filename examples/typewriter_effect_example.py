"""
打字机效果使用示例

展示如何使用 StreamInterceptor 和打字机效果方法实现丝滑的小说引擎体验
"""

from llm_engine.api_caller import LLMCaller, StreamInterceptor


def example_basic_typewriter():
    """基础打字机效果示例"""
    caller = LLMCaller()
    story = "你推开古老的木门，吱呀一声打破了寂静。房间里弥漫着淡淡的灰尘气息。"
    
    print("基础打字机效果：")
    for char in caller.stream_characters(story, delay_ms=50):
        print(char, end="", flush=True)
    print("\n")


def example_stream_with_interceptor():
    """结合 StreamInterceptor 的打字机效果"""
    caller = LLMCaller()
    
    # 模拟大模型输出：剧情文本 + JSON 状态更新
    mock_output = """你推开古老的木门，吱呀一声打破了寂静。房间里弥漫着淡淡的灰尘气息，阳光透过窗户洒在斑驳的地板上。
```json
{"choices":["继续探索","返回入口","检查角落"],"time_delta":{"advance_segments":1}}
"""
    
    # 创建流式生成器
    stream_generator = caller.stream_text(mock_output, chunk_size=18)
    
    # 创建流拦截器
    interceptor = StreamInterceptor(stream_generator)
    
    # 使用打字机效果输出剧情
    print("剧情文本（打字机效果）：")
    for char in caller.stream_with_typewriter_effect(interceptor.stream_story(), delay_ms=50):
        print(char, end="", flush=True)
    print("\n")
    
    # 获取状态更新
    state_update = interceptor.get_state_update()
    print("状态更新：", state_update)


def example_sse_frontend_simulation():
    """模拟前端 SSE 接收和打字机效果"""
    caller = LLMCaller()
    
    story = "你推开古老的木门，吱呀一声打破了寂静。房间里弥漫着淡淡的灰尘气息。"
    
    print("模拟前端 SSE 接收：")
    print("后端发送 chunk -> 前端接收 -> 打字机效果输出\n")
    
    # 后端发送 chunks
    for chunk in caller.stream_text(story, chunk_size=18):
        print(f"后端发送: {repr(chunk)}")
        
        # 前端接收后，使用打字机效果输出
        for char in caller.stream_characters(chunk, delay_ms=30):
            print(char, end="", flush=True)
    
    print("\n")


def example_adjustable_speed():
    """可调节速度的打字机效果"""
    caller = LLMCaller()
    story = "你推开古老的木门，吱呀一声打破了寂静。"
    
    speeds = [
        (30, "快速模式（30ms，约33字/秒）"),
        (50, "正常模式（50ms，约20字/秒）"),
        (80, "慢速模式（80ms，约12字/秒）"),
    ]
    
    for delay_ms, description in speeds:
        print(f"\n{description}:")
        for char in caller.stream_characters(story, delay_ms=delay_ms):
            print(char, end="", flush=True)
        print()


if __name__ == "__main__":
    print("=" * 60)
    print("打字机效果示例")
    print("=" * 60)
    
    print("\n【示例 1】基础打字机效果\n")
    example_basic_typewriter()
    
    print("\n【示例 2】结合 StreamInterceptor 的打字机效果\n")
    example_stream_with_interceptor()
    
    print("\n【示例 3】模拟前端 SSE 接收\n")
    example_sse_frontend_simulation()
    
    print("\n【示例 4】可调节速度\n")
    example_adjustable_speed()
