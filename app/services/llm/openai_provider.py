"""OpenAI（ChatGPT）厂商适配器。"""
from __future__ import annotations

from app.services.llm.provider import LLMProvider, LLMResult, LLMUsage


class OpenAIProvider(LLMProvider):
    vendor = "openai"

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResult:
        from openai import OpenAI  # 延迟导入：仅在使用该厂商时加载 SDK

        client = OpenAI(api_key=self.api_key, timeout=self.timeout)
        resp = client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        usage = resp.usage
        return LLMResult(
            text=resp.choices[0].message.content or "",
            usage=LLMUsage(
                prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                total_tokens=getattr(usage, "total_tokens", 0) or 0,
            ),
        )


def create_provider(*, api_key: str, model: str, timeout: int = 120) -> LLMProvider:
    return OpenAIProvider(api_key=api_key, model=model, timeout=timeout)
