"""LLM 交互服务层：多厂商适配、批量并发、用量记账、提示词管理。"""

from app.services.llm.provider import (
    LLMClientError,
    LLMConnectionError,
    LLMError,
    LLMAuthError,
    LLMProvider,
    LLMRateLimitError,
    LLMResult,
    LLMServerError,
    LLMTimeoutError,
    LLMUsage,
    get_default_provider,
    get_provider,
)
from app.services.llm.batch import BatchResult, batch_complete, batch_complete_detailed
from app.services.llm.usage import (
    estimate_tokens,
    get_usage_summary,
    read_usage_log,
    record_usage,
)

__all__ = [
    # Provider
    "LLMProvider",
    "LLMResult",
    "LLMUsage",
    "get_provider",
    "get_default_provider",
    # 异常
    "LLMError",
    "LLMTimeoutError",
    "LLMRateLimitError",
    "LLMAuthError",
    "LLMServerError",
    "LLMConnectionError",
    "LLMClientError",
    # Batch
    "batch_complete",
    "batch_complete_detailed",
    "BatchResult",
    # Usage
    "record_usage",
    "estimate_tokens",
    "read_usage_log",
    "get_usage_summary",
]
