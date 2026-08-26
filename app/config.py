import os
from dataclasses import dataclass, field
from functools import lru_cache


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str
    app_api_key: str
    seed_user_email: str
    embedding_model: str = "nomic-embed-text"
    embedding_dim: int = 512
    greenhouse_board_tokens: list[str] = field(default_factory=list)
    search_scheduler_enabled: bool = False
    match_threshold: float = 0.5
    tailoring_model: str = "qwen3.5"
    ollama_base_url: str = "http://localhost:11434"
    media_root: str = "./media"
    media_backend: str = "local"


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        app_api_key=os.environ["APP_API_KEY"],
        seed_user_email=os.environ.get("SEED_USER_EMAIL", "dev@localhost"),
        embedding_model=os.environ.get("EMBEDDING_MODEL", "nomic-embed-text"),
        greenhouse_board_tokens=_parse_csv(os.environ.get("GREENHOUSE_BOARD_TOKENS", "")),
        search_scheduler_enabled=_parse_bool(os.environ.get("SEARCH_SCHEDULER_ENABLED", "false")),
        tailoring_model=os.environ.get("TAILORING_MODEL", "qwen3.5"),
        ollama_base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        media_root=os.environ.get("MEDIA_ROOT", "./media"),
        media_backend=os.environ.get("MEDIA_BACKEND", "local"),
    )
