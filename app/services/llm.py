from dataclasses import dataclass
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.errors import UpstreamError

T = TypeVar("T", bound=BaseModel)

# No paid backend currently configured (local Ollama is free) — populate with
# per-model $/M input and output token rates if a paid backend is added later.
PRICING: dict[str, dict[str, float]] = {}


@dataclass
class LLMResult:
    parsed: BaseModel
    model: str
    input_tokens: int
    output_tokens: int


class LLMClient(Protocol):
    async def generate(
        self, *, system: str, user: str, output_model: type[BaseModel]
    ) -> LLMResult: ...


class OllamaLLMClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.tailoring_model
        self._client = httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=120.0)

    async def generate(
        self, *, system: str, user: str, output_model: type[BaseModel]
    ) -> LLMResult:
        try:
            response = await self._client.post(
                "/api/chat",
                json={
                    "model": self._model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "format": output_model.model_json_schema(),
                    "stream": False,
                },
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Tailoring generation request failed: {exc}") from exc
        content = data.get("message", {}).get("content")
        if not content:
            raise UpstreamError("Tailoring generation did not return parsed output")
        try:
            parsed = output_model.model_validate_json(content)
        except ValidationError as exc:
            raise UpstreamError(f"Tailoring generation returned invalid output: {exc}") from exc
        return LLMResult(
            parsed=parsed,
            model=data.get("model", self._model),
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
        )


_default_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _default_client
    if _default_client is None:
        _default_client = OllamaLLMClient()
    return _default_client


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = PRICING.get(model)
    if rates is None:
        return 0.0
    return (input_tokens / 1_000_000) * rates["input"] + (output_tokens / 1_000_000) * rates[
        "output"
    ]
