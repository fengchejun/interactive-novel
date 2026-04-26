from fastapi import FastAPI

from api.routes import router as api_router
from config import settings
from engine import InteractiveNovelEngine


app = FastAPI(title="Interactive Novel Project", version="0.1.0")
app.include_router(api_router)


def run_cli() -> None:
    engine = InteractiveNovelEngine()
    engine.bootstrap_demo_data()
    print("互动小说 CLI 已启动。输入 quit 退出；输入 /move 地点 进行移动。")
    while True:
        action = input("\n你的行动> ").strip()
        if action.lower() in {"quit", "exit"}:
            break
        if not action:
            continue
        result = engine.process_turn(action)
        print("\n--- 剧情 ---")
        print(result["final_story"])
        print("\n--- 可选行动 ---")
        for i, c in enumerate(result["choices"], start=1):
            print(f"{i}. {c}")
        print("\n--- 当前状态 ---")
        print(result["game_state"])
        if result["fired_events"]:
            print(f"\n触发事件: {', '.join(result['fired_events'])}")


if __name__ == "__main__":
    run_cli()
