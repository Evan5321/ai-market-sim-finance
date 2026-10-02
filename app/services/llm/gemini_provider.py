"""Google Gemini 厂商适配器（google-genai SDK）。"""
from __future__ import annotations

from app.services.llm.provider import LLMProvider, LLMResult, LLMUsage


class GeminiProvider(LLMProvider):
    vendor = "gemini"

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResult:
        from google import genai  # 延迟导入

        client = genai.Client(api_key=self.api_key)
        resp = client.models.generate_content(
            model=self.model,
            contents=user,
            config=genai.types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=max_tokens,
                temperature=temperature,
            ),
        )
        metadata = getattr(resp, "usage_metadata", None)
        return LLMResult(
            text=getattr(resp, "text", "") or "",
            usage=LLMUsage(
                prompt_tokens=getattr(metadata, "prompt_token_count", 0) or 0,
                completion_tokens=getattr(metadata, "candidates_token_count", 0) or 0,
                total_tokens=getattr(metadata, "total_token_count", 0) or 0,
            ),
        )


def create_provider(
    *, api_key: str, model: str, timeout: int = 120, base_url: str | None = None
) -> LLMProvider:
    return GeminiProvider(api_key=api_key, model=model, timeout=timeout)
