"""DeepSeek 官方平台适配器（OpenAI 兼容接口）。

- 官方 API 地址：https://api.deepseek.com
- 模型名示例：deepseek-v4-flash
- 复用 openai SDK，仅设置 base_url 与 vendor。
"""
from __future__ import annotations

from app.services.llm.openai_provider import OpenAIProvider
from app.services.llm.provider import LLMProvider

DEEPSEEK_BASE_URL = "https://api.deepseek.com"


class DeepSeekProvider(OpenAIProvider):
    """DeepSeek 官方平台适配器。"""

    vendor = "deepseek"


def create_provider(
    *, api_key: str, model: str, timeout: int = 120, base_url: str | None = None
) -> LLMProvider:
    return DeepSeekProvider(
        api_key=api_key,
        model=model,
        timeout=timeout,
        base_url=base_url or DEEPSEEK_BASE_URL,
    )
