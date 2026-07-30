import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    database_url: str
    app_api_key: str
    seed_user_email: str
    voyage_api_key: str
    embedding_model: str = "voyage-3-lite"
    embedding_dim: int = 512


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        app_api_key=os.environ["APP_API_KEY"],
        seed_user_email=os.environ.get("SEED_USER_EMAIL", "dev@localhost"),
        voyage_api_key=os.environ.get("VOYAGE_API_KEY", ""),
    )
