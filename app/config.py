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
    voyage_api_key: str
    embedding_model: str = "voyage-3-lite"
    embedding_dim: int = 512
    greenhouse_board_tokens: list[str] = field(default_factory=list)
    search_scheduler_enabled: bool = False
    match_threshold: float = 0.5
    anthropic_api_key: str = ""
    tailoring_model: str = "claude-sonnet-5"


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        app_api_key=os.environ["APP_API_KEY"],
        seed_user_email=os.environ.get("SEED_USER_EMAIL", "dev@localhost"),
        voyage_api_key=os.environ.get("VOYAGE_API_KEY", ""),
        greenhouse_board_tokens=_parse_csv(os.environ.get("GREENHOUSE_BOARD_TOKENS", "")),
        search_scheduler_enabled=_parse_bool(os.environ.get("SEARCH_SCHEDULER_ENABLED", "false")),
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        tailoring_model=os.environ.get("TAILORING_MODEL", "claude-sonnet-5"),
    )
