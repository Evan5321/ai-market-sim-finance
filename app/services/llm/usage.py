"""Token 用量记账与费用估算。

- 每次 LLM 调用后调用 record_usage() 追加到 data/usage_log.jsonl。
- 精确值来自厂商 usage 字段，估算值基于 tiktoken（不可用时降级）。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from threading import Lock

from app.services.llm.provider import LLMResult

logger = logging.getLogger(__name__)

_USAGE_LOG = Path("data/usage_log.jsonl")
_lock = Lock()

# 单价（美元 / 百万 token）占位值，后续按厂商模型精确定价：(输入, 输出)
_PRICING: dict[str, tuple[float, float]] = {
    "openai": (2.5, 10.0),
    "anthropic": (3.0, 15.0),
    "gemini": (1.25, 5.0),
}


def record_usage(
    vendor: str,
    model: str,
    step: str,
    result: LLMResult,
    extra: dict | None = None,
) -> dict:
    """记录一次调用用量并追加日志，返回记录内容。"""
    usage = result.usage
    prompt_price, completion_price = _PRICING.get(vendor, (0.0, 0.0))
    record = {
        "timestamp": datetime.now().isoformat(),
        "vendor": vendor,
        "model": model,
        "step": step,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "total_tokens": usage.total_tokens,
        "cost_usd": round(
            (usage.prompt_tokens / 1_000_000) * prompt_price
            + (usage.completion_tokens / 1_000_000) * completion_price,
            6,
        ),
        **(extra or {}),
    }
    with _lock:
        _USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with _USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    logger.info("[usage] vendor=%s step=%s tokens=%s", vendor, step, usage.total_tokens)
    return record


def estimate_tokens(text: str) -> int:
    """估算 token 数：优先 tiktoken，失败时按字符粗略估算。"""
    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:  # tiktoken 不可用时降级估算
        return max(1, len(text) // 2)


def read_usage_log() -> list[dict]:
    """读取全部用量记录（供统计面板使用）。"""
    if not _USAGE_LOG.exists():
        return []
    with _lock:
        records: list[dict] = []
        with _USAGE_LOG.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    records.append(json.loads(line))
        return records
