from typing import Protocol

import voyageai

from app.config import get_settings
from app.errors import UpstreamError


class EmbeddingClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class VoyageEmbeddingClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.embedding_model
        self._client = voyageai.AsyncClient(api_key=settings.voyage_api_key)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            result = await self._client.embed(texts, model=self._model)
        except Exception as exc:
            raise UpstreamError(f"Embedding request failed: {exc}") from exc
        return result.embeddings


_default_client: EmbeddingClient | None = None


def get_embedding_client() -> EmbeddingClient:
    global _default_client
    if _default_client is None:
        _default_client = VoyageEmbeddingClient()
    return _default_client
