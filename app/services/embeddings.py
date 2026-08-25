from typing import Protocol

import httpx

from app.config import get_settings
from app.errors import UpstreamError


class EmbeddingClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbeddingClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.embedding_model
        self._client = httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=60.0)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = await self._client.post(
                "/api/embed", json={"model": self._model, "input": texts}
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Embedding request failed: {exc}") from exc
        return data["embeddings"]


_default_client: EmbeddingClient | None = None


def get_embedding_client() -> EmbeddingClient:
    global _default_client
    if _default_client is None:
        _default_client = OllamaEmbeddingClient()
    return _default_client
