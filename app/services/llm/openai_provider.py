"""OpenAI（ChatGPT）厂商适配器。

同时作为 OpenAI 兼容接口的基类：DeepSeek、硅基流动等厂商仅需
继承本类并设置不同的 base_url（见 deepseek_provider / siliconflow_provider）。

内置重试策略（T1.6）：
- 超时 / 5xx → 指数退避重试
- 429 → 按 Retry-After 头等待后重试
- 401/403 → 直接抛出，不重试
"""
from __future__ import annotations

import logging
import time
from typing import Any

from app.services.llm.provider import (
    LLMAuthError,
    LLMClientError,
    LLMConnectionError,
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    LLMResult,
    LLMServerError,
    LLMTimeoutError,
    LLMUsage,
)

logger = logging.getLogger(__name__)

# 系统提示词固定前缀（Prompt Caching 友好，T6.1 预留）
_SYSTEM_PREFIX = "你是 AI 市场模拟系统的分析引擎。"


class OpenAIProvider(LLMProvider):
    """OpenAI 及兼容接口适配器。"""

    vendor = "openai"

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout: int = 120,
        base_url: str | None = None,
        max_retries: int = 2,
    ) -> None:
        super().__init__(api_key, model, timeout, base_url)
        self.max_retries = max_retries

    def _create_client(self) -> Any:
        """创建 OpenAI client（延迟导入 SDK）。"""
        from openai import OpenAI

        return OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,  # None 时使用 OpenAI 官方地址
            timeout=self.timeout,
        )

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResult:
        """执行一次文本补全调用，内置重试。"""
        full_system = f"{_SYSTEM_PREFIX}\n{system}"
        last_error: Exception | None = None

        for attempt in range(1 + self.max_retries):
            try:
                return self._do_complete(
                    full_system, user, max_tokens, temperature
                )
            except LLMRateLimitError as e:
                last_error = e
                if attempt < self.max_retries:
                    wait = e.retry_after or (2**attempt)
                    logger.warning(
                        "[llm] 429 限流，%.1fs 后重试 (attempt %d/%d)",
                        wait, attempt + 1, self.max_retries,
                    )
                    time.sleep(wait)
                else:
                    raise
            except (LLMTimeoutError, LLMServerError, LLMConnectionError) as e:
                last_error = e
                if attempt < self.max_retries:
                    wait = 2**attempt
                    logger.warning(
                        "[llm] %s，%ds 后重试 (attempt %d/%d)",
                        type(e).__name__, wait, attempt + 1, self.max_retries,
                    )
                    time.sleep(wait)
                else:
                    raise
            except (LLMAuthError, LLMClientError):
                raise  # 不可重试错误直接抛出

        raise LLMError(f"重试耗尽: {last_error}")

    def _do_complete(
        self,
        system: str,
        user: str,
        max_tokens: int,
        temperature: float,
    ) -> LLMResult:
        """实际调用 OpenAI API。"""
        from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError

        client = self._create_client()
        try:
            resp = client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )
        except APITimeoutError as e:
            raise LLMTimeoutError(f"请求超时: {e}") from e
        except APIConnectionError as e:
            raise LLMConnectionError(f"网络连接失败: {e}") from e
        except APIStatusError as e:
            code = e.status_code
            if code == 401 or code == 403:
                raise LLMAuthError(f"认证失败 ({code}): {e}") from e
            if code == 429:
                # 尝试读取 Retry-After 头
                retry_after = None
                if hasattr(e, "response") and e.response is not None:
                    retry_after_str = e.response.headers.get("retry-after")
                    if retry_after_str:
                        try:
                            retry_after = float(retry_after_str)
                        except ValueError:
                            pass
                raise LLMRateLimitError(
                    f"速率限制 (429): {e}", retry_after=retry_after
                ) from e
            if 500 <= code < 600:
                raise LLMServerError(f"服务端错误 ({code}): {e}") from e
            raise LLMClientError(f"客户端错误 ({code}): {e}") from e
        except APIError as e:
            raise LLMError(f"API 错误: {e}") from e

        # 解析 usage
        usage = resp.usage
        return LLMResult(
            text=resp.choices[0].message.content or "",
            usage=LLMUsage(
                prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                total_tokens=getattr(usage, "total_tokens", 0) or 0,
                cache_read_tokens=getattr(usage, "prompt_cache_hit_tokens", 0) or 0,
                cache_write_tokens=getattr(usage, "prompt_cache_miss_tokens", 0) or 0,
            ),
            raw=resp,
        )


def create_provider(
    *,
    api_key: str,
    model: str,
    timeout: int = 120,
    base_url: str | None = None,
    max_retries: int = 2,
) -> LLMProvider:
    return OpenAIProvider(
        api_key=api_key,
        model=model,
        timeout=timeout,
        base_url=base_url,
        max_retries=max_retries,
    )
