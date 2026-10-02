"""Anthropic（Claude）厂商适配器。"""
from __future__ import annotations

from app.services.llm.provider import LLMProvider, LLMResult, LLMUsage


class AnthropicProvider(LLMProvider):
    vendor = "anthropic"

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResult:
        from anthropic import Anthropic  # 延迟导入

        client = Anthropic(api_key=self.api_key, timeout=self.timeout)
        resp = client.messages.create(
            model=self.model,
            system=system,
            messages=[{"role": "user", "content": user}],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        text = "".join(
            block.text for block in resp.content if getattr(block, "type", "") == "text"
        )
        usage = resp.usage
        input_tokens = getattr(usage, "input_tokens", 0) or 0
        output_tokens = getattr(usage, "output_tokens", 0) or 0
        return LLMResult(
            text=text,
            usage=LLMUsage(
                prompt_tokens=input_tokens,
                completion_tokens=output_tokens,
                cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
                total_tokens=input_tokens + output_tokens,
            ),
        )


def create_provider(
    *, api_key: str, model: str, timeout: int = 120, base_url: str | None = None
) -> LLMProvider:
    return AnthropicProvider(api_key=api_key, model=model, timeout=timeout)
