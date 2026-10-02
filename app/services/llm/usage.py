"""Token 用量记账与费用估算。

- 每次 LLM 调用后调用 record_usage() 追加到 data/usage_log.jsonl。
- 精确值来自厂商 usage 字段，估算值基于 tiktoken（不可用时降级）。
- get_usage_summary() 汇总统计（供统计面板使用）。
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from threading import Lock

from app.services.llm.provider import LLMResult

logger = logging.getLogger(__name__)

_USAGE_LOG = Path("data/usage_log.jsonl")
_lock = Lock()

# 单价（美元 / 百万 token）：(输入, 输出)
# 参考各厂商官方定价页，按模型粒度精确化
_PRICING: dict[str, dict[str, tuple[float, float]]] = {
    "deepseek": {
        "deepseek-v4-flash": (0.27, 1.1),
        "deepseek-chat": (0.27, 1.1),
        "deepseek-reasoner": (0.55, 2.19),
        "_default": (0.27, 1.1),
    },
    "siliconflow": {
        "_default": (0.27, 1.1),
    },
    "openai": {
        "gpt-4o": (2.5, 10.0),
        "gpt-4o-mini": (0.15, 0.6),
        "_default": (2.5, 10.0),
    },
    "anthropic": {
        "claude-sonnet-4-20250514": (3.0, 15.0),
        "_default": (3.0, 15.0),
    },
    "gemini": {
        "gemini-2.5-pro": (1.25, 5.0),
        "_default": (1.25, 5.0),
    },
}


def _get_price(vendor: str, model: str) -> tuple[float, float]:
    """获取指定厂商+模型的单价。"""
    vendor_prices = _PRICING.get(vendor.lower(), {"_default": (0.0, 0.0)})
    return vendor_prices.get(model, vendor_prices.get("_default", (0.0, 0.0)))


def record_usage(
    vendor: str,
    model: str,
    step: str,
    result: LLMResult,
    extra: dict | None = None,
) -> dict:
    """记录一次调用用量并追加日志，返回记录内容。"""
    usage = result.usage
    prompt_price, completion_price = _get_price(vendor, model)

    # 缓存命中的输入 token 按更低价格计费（部分厂商缓存读免费或折扣）
    cache_discount = 0.0
    if usage.cache_read_tokens > 0:
        # DeepSeek 缓存命中价格为 0.07/M（约正常 1/4）
        cache_discount = (usage.cache_read_tokens / 1_000_000) * (
            prompt_price - prompt_price * 0.25
        )

    cost = (
        (usage.prompt_tokens / 1_000_000) * prompt_price
        + (usage.completion_tokens / 1_000_000) * completion_price
        - cache_discount
    )

    record = {
        "timestamp": datetime.now().isoformat(),
        "vendor": vendor,
        "model": model,
        "step": step,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "total_tokens": usage.total_tokens,
        "cost_usd": round(max(cost, 0.0), 6),
        **(extra or {}),
    }
    with _lock:
        _USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with _USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    logger.info(
        "[usage] vendor=%s model=%s step=%s tokens=%s cost=$%.6f",
        vendor, model, step, usage.total_tokens, record["cost_usd"],
    )
    return record


def estimate_tokens(text: str) -> int:
    """估算 token 数：优先 tiktoken，失败时按字符粗略估算。"""
    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:  # tiktoken 不可用时降级估算
        # 中文约 1 字 ≈ 1.5 token，英文约 4 字符 ≈ 1 token
        cjk_count = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
        other_count = len(text) - cjk_count
        return max(1, int(cjk_count * 1.5 + other_count / 4))


def read_usage_log() -> list[dict]:
    """读取全部用量记录。"""
    if not _USAGE_LOG.exists():
        return []
    with _lock:
        records: list[dict] = []
        with _USAGE_LOG.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    records.append(json.loads(line))
        return records


def get_usage_summary() -> dict:
    """汇总用量统计（供统计面板 / T6.3 使用）。

    返回示例：
    {
        "total": {"calls": 10, "prompt_tokens": 5000, "completion_tokens": 3000, "total_tokens": 8000, "cost_usd": 0.05},
        "by_vendor": {"deepseek": {...}, ...},
        "by_step": {"persona_generation": {...}, ...},
    }
    """
    records = read_usage_log()
    if not records:
        return {
            "total": {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost_usd": 0.0},
            "by_vendor": {},
            "by_step": {},
        }

    def _empty():
        return {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost_usd": 0.0}

    total = _empty()
    by_vendor: dict[str, dict] = defaultdict(_empty)
    by_step: dict[str, dict] = defaultdict(_empty)

    for r in records:
        for bucket in (total, by_vendor[r["vendor"]], by_step[r.get("step", "unknown")]):
            bucket["calls"] += 1
            bucket["prompt_tokens"] += r.get("prompt_tokens", 0)
            bucket["completion_tokens"] += r.get("completion_tokens", 0)
            bucket["total_tokens"] += r.get("total_tokens", 0)
            bucket["cost_usd"] = round(bucket["cost_usd"] + r.get("cost_usd", 0.0), 6)

    return {"total": total, "by_vendor": dict(by_vendor), "by_step": dict(by_step)}
