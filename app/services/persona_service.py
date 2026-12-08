"""用户画像生成服务（Step 3）。

职责：
- 基于项目输入 + 用户属性调查，构造提示词并调用 LLM 生成画像（T2.1/T2.2）；
- 校验输出 JSON 并持久化（T2.3）；
- 提供复用接口，跳过 LLM 调用以节省 Token（T2.4）；
- 用户属性调查选项注入提示词（T2.5）。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Callable

from app.models.schemas import Persona, PersonaProfile
from app.models.project import Project
from app.services import storage_service as storage
from app.services.llm.batch import batch_complete_detailed, BatchResult
from app.services.llm.prompts.manager import load_prompt
from app.services.llm.provider import LLMError, LLMProvider
from app.services.llm.usage import record_usage

logger = logging.getLogger(__name__)

# 每个批次生成的画像数（平衡 Token 用量和并发度）
_BATCH_SIZE = 5


def _strip_markdown(text: str) -> str:
    """去除 LLM 输出中可能包裹的 markdown 代码块标记。"""
    text = text.strip()
    if text.startswith("```"):
        # 移除 ```json 或 ``` 开头
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    return text.strip()


def _parse_personas(text: str, expected_count: int) -> list[Persona]:
    """解析 LLM 输出为 Persona 列表，带容错处理。

    - 去除 markdown 代码块标记
    - 尝试 JSON 解析
    - 逐条 pydantic 校验，跳过不合法条目
    """
    cleaned = _strip_markdown(text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        # 尝试提取第一个 JSON 数组
        match = re.search(r"\[.*\]", cleaned, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
            except json.JSONDecodeError as e:
                logger.error("[persona] JSON 解析失败: %s", e)
                return []
        else:
            logger.error("[persona] 无法从输出中提取 JSON 数组")
            return []

    if not isinstance(data, list):
        logger.error("[persona] 输出不是 JSON 数组: %s", type(data))
        return []

    personas: list[Persona] = []
    for item in data:
        try:
            personas.append(Persona(**item))
        except Exception as e:
            logger.warning("[persona] 跳过不合法画像: %s", e)
    return personas


def _build_input_summary(project: Project) -> str:
    """从项目输入构造提示词中的产品/商业问题摘要。"""
    entry = project.entry_type
    inp = project.input

    if entry == "build_product":
        parts = []
        if name := inp.get("product_name"):
            parts.append(f"产品名称：{name}")
        if perf := inp.get("product_performance"):
            parts.append(f"性能描述：{perf}")
        if usage_text := inp.get("product_usage"):
            parts.append(f"主要用途：{usage_text}")
        if features := inp.get("product_features"):
            parts.append(f"特色卖点：{features}")
        return "\n".join(parts) if parts else "（未提供产品信息）"

    elif entry == "business_question":
        parts = []
        if q := inp.get("business_question"):
            parts.append(f"商业问题：{q}")
        if h := inp.get("hypothesis"):
            parts.append(f"假设陈述：{h}")
        return "\n".join(parts) if parts else "（未提供商业问题）"

    return str(inp)


class PersonaService:
    """画像生成服务。"""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        max_workers: int = 5,
        batch_size: int = _BATCH_SIZE,
    ) -> None:
        self.provider = provider
        self.max_workers = max_workers
        self.batch_size = batch_size

    def generate(
        self,
        project: Project,
        persona_count: int = 10,
        selected_attributes: list[str] | None = None,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> PersonaProfile:
        """生成一批用户画像。

        流程：
        1. 将 N 个画像拆分为多个批次（每批 batch_size 个）
        2. 并发调用 LLM 生成
        3. 解析校验 JSON 输出
        4. 合并结果并落盘
        5. 记录 Token 用量
        """
        from app.config import get_settings

        settings = get_settings()
        input_summary = _build_input_summary(project)
        attr_str = "、".join(selected_attributes) if selected_attributes else "（由 LLM 自主决定）"

        # 构造批次任务
        tasks: list[dict] = []
        batches: list[tuple[int, int]] = []  # (start_index, count)
        for start in range(0, persona_count, self.batch_size):
            count = min(self.batch_size, persona_count - start)
            batches.append((start, count))
            uid_start = f"U-{start + 1:03d}"
            user_prompt = load_prompt(
                "persona",
                persona_count=str(count),
                uid_start=uid_start,
                selected_attributes=attr_str,
                input_summary=input_summary,
            )
            tasks.append({
                "system": "你是市场调研专家，请按要求输出 JSON 格式的用户画像。",
                "user": user_prompt,
                "max_tokens": settings.max_tokens_per_call,
                "temperature": 0.8,
            })

        logger.info("[persona] 生成 %d 个画像，分 %d 批并发", persona_count, len(tasks))

        # 并发调用
        batch_result: BatchResult = batch_complete_detailed(
            self.provider, tasks,
            max_workers=self.max_workers,
            progress_cb=progress_cb,
        )

        # 记录用量
        for index, result in enumerate(batch_result.results_by_index):
            if result is None:
                continue
            record_usage(
                vendor=self.provider.vendor,
                model=self.provider.model,
                step="persona_generation",
                result=result,
                extra={"batch_index": index},
            )

        # 解析并合并（按原始任务下标映射批次，避免失败批次导致错位）
        all_personas: list[Persona] = []
        for index, result in enumerate(batch_result.results_by_index):
            if result is None:
                continue
            start, count = batches[index] if index < len(batches) else (0, 0)
            personas = _parse_personas(result.text, count)
            # 确保 user_id 唯一且递增
            for j, p in enumerate(personas):
                if not p.user_id:
                    p.user_id = f"U-{start + j + 1:03d}"
            all_personas.extend(personas)

        if batch_result.errors:
            logger.warning(
                "[persona] %d 批成功，%d 批失败: %s",
                batch_result.success_count, batch_result.error_count,
                batch_result.errors,
            )

        if not all_personas:
            raise LLMError("画像生成失败：所有批次均未产生有效结果")

        # 构造 PersonaProfile 并落盘
        profile_id = storage.new_id("P")
        profile = PersonaProfile(
            profile_id=profile_id,
            project_id=project.project_id,
            personas=all_personas,
            llm_meta={
                "vendor": self.provider.vendor,
                "model": self.provider.model,
                "batch_count": len(tasks),
                "success_count": batch_result.success_count,
                "error_count": batch_result.error_count,
                "total_tokens": batch_result.total_tokens,
                "prompt_tokens": batch_result.total_prompt_tokens,
                "completion_tokens": batch_result.total_completion_tokens,
                "generated_at": datetime.now().isoformat(),
            },
        )

        # 持久化
        path = storage.persona_path(profile_id)
        storage.save_json(path, profile.model_dump())
        logger.info("[persona] 画像已保存: %s（%d 个画像）", path, len(all_personas))

        return profile

    def reuse(self, profile_id: str) -> PersonaProfile:
        """复用已保存画像（不调用 LLM）。"""
        path = storage.persona_path(profile_id)
        data = storage.load_json(path)
        if data is None:
            raise FileNotFoundError(f"画像不存在: {profile_id}")
        logger.info("[persona] 复用画像: %s（无 LLM 调用）", profile_id)
        return PersonaProfile(**data)

    def list_all(self) -> list[dict[str, Any]]:
        """画像库列表（供前端选择复用）。"""
        results: list[dict[str, Any]] = []
        for path in storage.list_files(storage.PROFILES_DIR):
            data = storage.load_json(path)
            if data:
                results.append({
                    "profile_id": data.get("profile_id", path.stem),
                    "project_id": data.get("project_id", ""),
                    "persona_count": len(data.get("personas", [])),
                    "vendor": data.get("llm_meta", {}).get("vendor", ""),
                    "generated_at": data.get("llm_meta", {}).get("generated_at", ""),
                })
        return results
