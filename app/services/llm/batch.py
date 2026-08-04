"""LLM 并发批量调用（Token 节省策略之一：并发压缩等待、批量产出）。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from app.services.llm.provider import LLMProvider, LLMResult

# 进度回调：(已完成数, 总数)
ProgressCallback = Callable[[int, int], None]


def batch_complete(
    provider: LLMProvider,
    tasks: list[dict],
    max_workers: int = 5,
    progress_cb: ProgressCallback | None = None,
) -> list[LLMResult]:
    """并发执行多个 complete 调用，结果顺序与 tasks 保持一致。

    tasks 元素为 complete 关键字参数：
        {"system": ..., "user": ..., "max_tokens": ..., "temperature": ...}
    """
    results: list[LLMResult | None] = [None] * len(tasks)
    done_count = 0

    def _run(index: int, task: dict) -> tuple[int, LLMResult]:
        return index, provider.complete(**task)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_run, i, task) for i, task in enumerate(tasks)]
        for future in as_completed(futures):
            index, result = future.result()
            results[index] = result
            if progress_cb:
                done_count += 1
                progress_cb(done_count, len(tasks))
    return [r for r in results if r is not None]
