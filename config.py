import os
from dataclasses import dataclass


@dataclass
class Settings:
    project_root: str = os.path.dirname(os.path.abspath(__file__))
    data_dir: str = os.path.join(project_root, "data")
    sqlite_path: str = os.path.join(project_root, "data", "interactive_novel.db")
    vector_store_path: str = os.path.join(project_root, "data", "vector_store.json")
    llm_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    llm_model_name: str = os.getenv("LLM_MODEL_NAME", "deepseek-chat")
    summary_model_name: str = os.getenv("SUMMARY_MODEL_NAME", "deepseek-chat")
    summary_trigger_turns: int = int(os.getenv("SUMMARY_TRIGGER_TURNS", "20"))
    recent_history_turns: int = int(os.getenv("RECENT_HISTORY_TURNS", "8"))
    host: str = os.getenv("APP_HOST", "127.0.0.1")
    port: int = int(os.getenv("APP_PORT", "8000"))


settings = Settings()
