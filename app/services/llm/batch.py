"""LLM 并发批量调用（Token 节省策略之一：并发压缩等待、批量产出）。

- batch_complete()：线程池并发执行多个 complete 调用
- 自动记录 usage（若传入 vendor/model/step）
- 单个任务失败不影响其他任务（收集错误后返回）
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from app.services.llm.provider import LLMError, LLMProvider, LLMResult

logger = logging.getLogger(__name__)

# 进度回调：(已完成数, 总数]
ProgressCallback = Callable[[int, int], None]


@dataclass
class BatchResult:
    """批量调用结果。"""

    results: list[LLMResult]
    errors: list[tuple[int, str]]  # (task_index, error_message)
    total_prompt_tokens: int
    total_completion_tokens: int
    total_tokens: int
    # 与任务下标对齐；失败任务为 None，供需要按批次映射分组的调用方使用
    results_by_index: list[LLMResult | None] = field(default_factory=list)

    @property
    def success_count(self) -> int:
        return len(self.results)

    @property
    def error_count(self) -> int:
        return len(self.errors)


def batch_complete(
    provider: LLMProvider,
    tasks: list[dict],
    max_workers: int = 5,
    progress_cb: ProgressCallback | None = None,
) -> list[LLMResult]:
    """并发执行多个 complete 调用，结果顺序与 tasks 保持一致。

    tasks 元素为 complete 关键字参数：
        {"system": ..., "user": ..., "max_tokens": ..., "temperature": ...}

    单个任务失败时该位置返回 None，不阻塞其他任务。
    """
    results: list[LLMResult | None] = [None] * len(tasks)
    errors: list[tuple[int, str]] = []
    done_count = 0

    def _run(index: int, task: dict) -> tuple[int, LLMResult | None, str | None]:
        try:
            result = provider.complete(**task)
            return index, result, None
        except LLMError as e:
            return index, None, str(e)
        except Exception as e:
            return index, None, f"未知错误: {e}"

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_run, i, task) for i, task in enumerate(tasks)]
        for future in as_completed(futures):
            index, result, error = future.result()
            if result is not None:
                results[index] = result
            else:
                errors.append((index, error or "未知错误"))
                logger.error("[batch] task %d 失败: %s", index, error)
            done_count += 1
            if progress_cb:
                progress_cb(done_count, len(tasks))

    return [r for r in results if r is not None]


def batch_complete_detailed(
    provider: LLMProvider,
    tasks: list[dict],
    max_workers: int = 5,
    progress_cb: ProgressCallback | None = None,
) -> BatchResult:
    """并发执行并返回详细结果（含错误信息和 token 汇总）。

    适用于需要统计用量和错误详情的场景（如 persona_service / simulation_service）。
    """
    raw_results: list[LLMResult | None] = [None] * len(tasks)
    errors: list[tuple[int, str]] = []
    done_count = 0

    def _run(index: int, task: dict) -> tuple[int, LLMResult | None, str | None]:
        try:
            result = provider.complete(**task)
            return index, result, None
        except LLMError as e:
            return index, None, str(e)
        except Exception as e:
            return index, None, f"未知错误: {e}"

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_run, i, task) for i, task in enumerate(tasks)]
        for future in as_completed(futures):
            index, result, error = future.result()
            if result is not None:
                raw_results[index] = result
            else:
                errors.append((index, error or "未知错误"))
                logger.error("[batch] task %d 失败: %s", index, error)
            done_count += 1
            if progress_cb:
                progress_cb(done_count, len(tasks))

    valid_results = [r for r in raw_results if r is not None]
    total_prompt = sum(r.usage.prompt_tokens for r in valid_results)
    total_completion = sum(r.usage.completion_tokens for r in valid_results)
    total = sum(r.usage.total_tokens for r in valid_results)

    return BatchResult(
        results=valid_results,
        errors=errors,
        total_prompt_tokens=total_prompt,
        total_completion_tokens=total_completion,
        total_tokens=total,
        results_by_index=raw_results,
    )
