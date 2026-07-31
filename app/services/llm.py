from dataclasses import dataclass
from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel

from app.config import get_settings
from app.errors import UpstreamError

T = TypeVar("T", bound=BaseModel)

PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-5": {"input": 3.00, "output": 15.00},
}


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


class AnthropicLLMClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.tailoring_model
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    async def generate(
        self, *, system: str, user: str, output_model: type[BaseModel]
    ) -> LLMResult:
        try:
            response = await self._client.messages.parse(
                model=self._model,
                max_tokens=4096,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=output_model,
            )
        except Exception as exc:
            raise UpstreamError(f"Tailoring generation request failed: {exc}") from exc
        if response.stop_reason == "refusal":
            raise UpstreamError("Tailoring generation was refused by the model")
        if response.parsed_output is None:
            raise UpstreamError("Tailoring generation did not return parsed output")
        return LLMResult(
            parsed=response.parsed_output,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


_default_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _default_client
    if _default_client is None:
        _default_client = AnthropicLLMClient()
    return _default_client


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = PRICING.get(model)
    if rates is None:
        return 0.0
    return (input_tokens / 1_000_000) * rates["input"] + (output_tokens / 1_000_000) * rates[
        "output"
    ]
