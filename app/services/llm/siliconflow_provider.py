"""硅基流动（SiliconFlow）平台适配器（OpenAI 兼容接口）。

- 平台 API 地址：https://api.siliconflow.cn/v1
- 模型名示例：deepseek-ai/DeepSeek-V4-Flash（硅基流动模型名通常带厂商前缀）
- 复用 openai SDK，仅设置 base_url 与 vendor。
"""
from __future__ import annotations

from app.services.llm.openai_provider import OpenAIProvider
from app.services.llm.provider import LLMProvider

SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"


class SiliconFlowProvider(OpenAIProvider):
    """硅基流动平台适配器。"""

    vendor = "siliconflow"


def create_provider(
    *, api_key: str, model: str, timeout: int = 120, base_url: str | None = None
) -> LLMProvider:
    return SiliconFlowProvider(
        api_key=api_key,
        model=model,
        timeout=timeout,
        base_url=base_url or SILICONFLOW_BASE_URL,
    )
