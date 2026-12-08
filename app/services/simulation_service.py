"""模拟交互服务（Step 4）。

职责：
- 基于画像 + 实验分组配置 + 目标指标，构造提示词并调用 LLM 生成行为序列（T3.1/T3.2）；
- 校验输出（user_id/group/events/conversion/timestamp）并落盘（T3.2）；
- 提供复用接口（T3.3）；
- A/B 测试分组配置驱动提示词与落盘字段（T3.4）。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from app.models.schemas import ExperimentGroup, PersonaProfile, Simulation, SimulatedUser
from app.services import storage_service as storage
from app.services.llm.batch import ProgressCallback, batch_complete_detailed
from app.services.llm.prompts.manager import load_prompt
from app.services.llm.provider import LLMError, LLMProvider
from app.services.llm.usage import record_usage

logger = logging.getLogger(__name__)

# 默认分组用户数（未在配置中指定时使用）
_DEFAULT_USERS_PER_GROUP = 10

# 单次 LLM 调用最多生成的用户数，避免输出 JSON 被 max_tokens 截断
MAX_USERS_PER_CALL = 10


def _strip_markdown(text: str) -> str:
    """去除 LLM 输出中可能包裹的 markdown 代码块标记。"""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    return text.strip()


def _parse_users(
    text: str,
    expected_count: int,
    group_name: str,
    uid_start: int,
) -> list[SimulatedUser]:
    """解析 LLM 输出为 SimulatedUser 列表，带容错处理。

    - 去除 markdown 代码块标记
    - 尝试 JSON 解析，失败时提取第一个 JSON 数组
    - 逐条 pydantic 校验，跳过不合法条目
    - 回填 group（保证归属正确）与 user_id（按 uid_start 连续编号）
    """
    cleaned = _strip_markdown(text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", cleaned, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
            except json.JSONDecodeError as e:
                logger.error("[simulation] JSON 解析失败: %s", e)
                return []
        else:
            logger.error("[simulation] 无法从输出中提取 JSON 数组")
            return []

    if not isinstance(data, list):
        logger.error("[simulation] 输出不是 JSON 数组: %s", type(data))
        return []

    users: list[SimulatedUser] = []
    for i, item in enumerate(data):
        try:
            user = SimulatedUser(**item)
        except Exception as e:
            logger.warning("[simulation] 跳过不合法用户: %s", e)
            continue
        # 回填归属与编号，保证分组与全局唯一性
        if not user.group:
            user.group = group_name
        if not user.user_id:
            user.user_id = f"U-{uid_start + i:03d}"
        users.append(user)
    return users


def _normalize_groups(experiment: dict, personas: list) -> list[ExperimentGroup]:
    """规范化分组配置（T3.4）。

    从 experiment["groups"] 读取分组；未配置时默认 A/B 两组。
    每组用户数取配置值，缺省用 _DEFAULT_USERS_PER_GROUP。
    """
    raw_groups = experiment.get("groups") or [
        {"name": "A", "label": "对照组", "description": "基准方案"},
        {"name": "B", "label": "实验组", "description": "实验方案"},
    ]

    default_count = int(experiment.get("users_per_group") or _DEFAULT_USERS_PER_GROUP)
    groups: list[ExperimentGroup] = []
    for raw in raw_groups:
        if isinstance(raw, ExperimentGroup):
            g = raw
            if not g.count or g.count <= 0:
                g.count = _derive_count(len(raw_groups), personas, default_count)
        else:
            raw_dict = dict(raw)
            count = raw_dict.get("count")
            if not count or count <= 0:
                raw_dict["count"] = _derive_count(len(raw_groups), personas, default_count)
            g = ExperimentGroup(**raw_dict)
        groups.append(g)
    return groups


def _derive_count(num_groups: int, personas: list, default_count: int) -> int:
    """推导组用户数：优先按画像均分，否则用默认值。"""
    if personas:
        return max(1, len(personas) // max(1, num_groups))
    return default_count


class SimulationService:
    """模拟交互服务。"""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        max_workers: int = 5,
    ) -> None:
        self.provider = provider
        self.max_workers = max_workers

    def run(
        self,
        project_id: str,
        profile_id: str,
        experiment: dict,
        metrics: list[str] | None = None,
        rounds: int = 1,
        progress_cb: ProgressCallback | None = None,
    ) -> Simulation:
        """运行模拟交互。

        流程：
        1. 加载画像作为行为依据
        2. 规范化分组配置（T3.4）
        3. 按「分组 × 轮次」构造并发任务
        4. batch_complete_detailed 并发生成 + 进度回调
        5. 解析校验行为序列，回填分组与编号
        6. 记录 Token 用量并落盘
        """
        from app.config import get_settings

        # 1. 加载画像
        profile_data = storage.load_json(storage.persona_path(profile_id))
        if profile_data is None:
            raise FileNotFoundError(f"画像不存在: {profile_id}")
        profile = PersonaProfile(**profile_data)
        personas = profile.personas

        # 2. 规范化分组配置
        groups = _normalize_groups(experiment, personas)
        metrics_list = metrics or []
        rounds = max(1, rounds)

        # M1: 指标注册表解析 —— 已知指标映射为定义（供落盘），未知项仅保留在提示词中
        from app.services.metrics.registry import get_registry

        resolved_metrics, unknown_items = get_registry().resolve_with_unknown(
            metrics_list
        )
        prompt_metric_labels = [d.name for d in resolved_metrics] + unknown_items

        # 构造提示词上下文
        experiment_text = self._build_experiment_text(
            experiment, groups, metrics=prompt_metric_labels
        )
        metrics_text = (
            "、".join(prompt_metric_labels)
            if prompt_metric_labels
            else "（由 LLM 自主判断所有指标）"
        )
        # T6.2: 请求压缩 — 仅保留画像关键字段，减少 prompt token 消耗
        persona_json = json.dumps(
            [{"user_id": p.user_id, "attributes": p.attributes,
              "behavior_features": p.behavior_features} for p in personas],
            ensure_ascii=False,
        )
        settings = get_settings()

        # 3. 构造任务：每组每轮按小批次拆分，避免单次输出过大导致 JSON 截断
        tasks: list[dict] = []
        task_meta: list[tuple[str, int, int]] = []  # (group_name, count, uid_start)
        uid_offset = 0
        for round_idx in range(rounds):
            for group in groups:
                remaining = group.count
                while remaining > 0:
                    chunk_count = min(remaining, MAX_USERS_PER_CALL)
                    uid_start = uid_offset + 1
                    user_prompt = load_prompt(
                        "simulation",
                        experiment=experiment_text,
                        metrics=metrics_text,
                        persona_json=persona_json,
                        user_count=str(chunk_count),
                        group_name=group.name,
                        group_label=group.label or group.name,
                        group_description=group.description or "（无特殊说明）",
                        uid_start=f"U-{uid_start:03d}",
                    )
                    tasks.append({
                        "system": "你是消费者行为模拟引擎，请按要求输出 JSON 格式的行为序列。",
                        "user": user_prompt,
                        "max_tokens": settings.max_tokens_per_call,
                        "temperature": 0.8,
                    })
                    task_meta.append((group.name, chunk_count, uid_start))
                    uid_offset += chunk_count
                    remaining -= chunk_count

        logger.info(
            "[simulation] 模拟 %d 组 × %d 轮，共 %d 个用户，%d 个并发任务（每批最多 %d 人）",
            len(groups), rounds, uid_offset, len(tasks), MAX_USERS_PER_CALL,
        )

        if self.provider is None:
            raise LLMError("模拟服务未配置 LLM Provider")

        # 4. 并发调用
        batch_result = batch_complete_detailed(
            self.provider, tasks,
            max_workers=min(self.max_workers, 3),
            progress_cb=progress_cb,
        )

        # 4.1 对失败批次补跑一次，降低瞬时连接错误造成的样本缺失
        if batch_result.errors:
            failed_indices = [index for index, _ in batch_result.errors]
            logger.warning(
                "[simulation] %d 个批次失败，开始补跑: %s",
                len(failed_indices), failed_indices,
            )
            retry_tasks = [tasks[index] for index in failed_indices]
            retry_result = batch_complete_detailed(
                self.provider,
                retry_tasks,
                max_workers=min(self.max_workers, 2),
            )
            for offset, original_index in enumerate(failed_indices):
                if offset < len(retry_result.results_by_index):
                    batch_result.results_by_index[original_index] = (
                        retry_result.results_by_index[offset]
                    )
            batch_result.total_prompt_tokens += retry_result.total_prompt_tokens
            batch_result.total_completion_tokens += retry_result.total_completion_tokens
            batch_result.total_tokens += retry_result.total_tokens
            batch_result.results = [
                result for result in batch_result.results_by_index if result is not None
            ]
            batch_result.errors = [
                (index, message)
                for index, message in batch_result.errors
                if batch_result.results_by_index[index] is None
            ]
            logger.info(
                "[simulation] 补跑完成：成功 %d 批，仍失败 %d 批",
                len(retry_result.results), len(batch_result.errors),
            )
            if progress_cb:
                progress_cb(len(tasks), len(tasks))

        # 记录用量
        for index, result in enumerate(batch_result.results_by_index):
            if result is None:
                continue
            record_usage(
                vendor=self.provider.vendor,
                model=self.provider.model,
                step="simulation",
                result=result,
                extra={"batch_index": index},
            )

        # 5. 解析并合并（按原始任务下标映射分组，避免失败批次导致错位）
        all_users: list[SimulatedUser] = []
        used_ids: set[str] = set()
        for index, result in enumerate(batch_result.results_by_index):
            if result is None or index >= len(task_meta):
                continue
            group_name, count, uid_start = task_meta[index]
            users = _parse_users(result.text, count, group_name, uid_start)
            for user in users:
                # 保证 user_id 全局唯一（LLM 偶发重复时加后缀）
                if user.user_id in used_ids:
                    user.user_id = f"{user.user_id}-{group_name}"
                used_ids.add(user.user_id)
            all_users.extend(users)

        if batch_result.errors:
            logger.warning(
                "[simulation] %d 批成功，%d 批失败: %s",
                batch_result.success_count, batch_result.error_count,
                batch_result.errors,
            )

        if not all_users:
            raise LLMError("模拟失败：所有任务均未产生有效行为序列")

        # 6. 构造 Simulation 并落盘
        simulation_id = storage.new_id("S")
        simulation = Simulation(
            simulation_id=simulation_id,
            project_id=project_id,
            profile_id=profile_id,
            experiment=self._build_experiment_record(
                experiment, groups, resolved_metrics=resolved_metrics, rounds=rounds
            ),
            users=all_users,
            llm_meta={
                "vendor": self.provider.vendor,
                "model": self.provider.model,
                "rounds": rounds,
                "batch_count": len(tasks),
                "success_count": batch_result.success_count,
                "error_count": batch_result.error_count,
                "total_tokens": batch_result.total_tokens,
                "prompt_tokens": batch_result.total_prompt_tokens,
                "completion_tokens": batch_result.total_completion_tokens,
                "generated_at": datetime.now().isoformat(),
            },
        )

        path = storage.simulation_path(simulation_id)
        storage.save_json(path, simulation.model_dump(mode="json"))
        logger.info("[simulation] 模拟数据已保存: %s（%d 个用户）", path, len(all_users))

        return simulation

    def reuse(self, simulation_id: str) -> Simulation:
        """复用已保存的模拟数据（不调用 LLM）。"""
        path = storage.simulation_path(simulation_id)
        data = storage.load_json(path)
        if data is None:
            raise FileNotFoundError(f"模拟数据不存在: {simulation_id}")
        logger.info("[simulation] 复用模拟数据: %s（无 LLM 调用）", simulation_id)
        return Simulation(**data)

    def list_all(self) -> list[dict[str, Any]]:
        """模拟数据列表（供前端选择复用）。"""
        results: list[dict[str, Any]] = []
        for path in storage.list_files(storage.SIMULATIONS_DIR):
            data = storage.load_json(path)
            if data:
                results.append({
                    "simulation_id": data.get("simulation_id", path.stem),
                    "project_id": data.get("project_id", ""),
                    "profile_id": data.get("profile_id", ""),
                    "user_count": len(data.get("users", [])),
                    "groups": data.get("experiment", {}).get("groups", []),
                    "vendor": data.get("llm_meta", {}).get("vendor", ""),
                    "generated_at": data.get("llm_meta", {}).get("generated_at", ""),
                })
        return results

    # ---------- 内部辅助 ----------
    # HEADS 指标分类索引（用于构造指标分析重点上下文）
    _HEADS_CATEGORIES: dict[str, str] = {
        "新增用户数/下载量": "用户获取与增长",
        "获客成本 (CAC)": "用户获取与增长",
        "激活率": "用户获取与增长",
        "渠道转化率": "用户获取与增长",
        "病毒传播系数": "用户获取与增长",
        "活跃用户数 (DAU/WAU/MAU)": "用户活跃与参与",
        "DAU/MAU 比率": "用户活跃与参与",
        "使用时长与频率": "用户活跃与参与",
        "核心功能使用率": "用户活跃与参与",
        "页面浏览量 (PV)": "用户活跃与参与",
        "客户终身价值 (LTV)": "商业与财务",
        "LTV/CAC 比率": "商业与财务",
        "月度/年度经常性收入 (MRR/ARR)": "商业与财务",
        "客单价 (AOV)": "商业与财务",
        "复购率": "商业与财务",
        "购物车放弃率": "商业与财务",
        "营收及营收增长率": "商业与财务",
        "净推荐值 (NPS)": "用户满意度与忠诚度",
        "客户满意度 (CSAT)": "用户满意度与忠诚度",
        "用户反馈评分/评论": "用户满意度与忠诚度",
        "客户服务请求量/解决率": "用户满意度与忠诚度",
        "产品-市场匹配 (PMF)": "产品与市场契合度",
    }

    def _build_metrics_context(self, metrics: list[str]) -> str:
        """按 HEADS 分类组织指标摘要，供提示词 {experiment} 使用。"""
        from collections import defaultdict

        by_cat: dict[str, list[str]] = defaultdict(list)
        for m in metrics:
            cat = self._HEADS_CATEGORIES.get(m, "其他")
            by_cat[cat].append(m)

        cat_order = [
            "用户获取与增长", "用户活跃与参与", "商业与财务",
            "用户满意度与忠诚度", "产品与市场契合度", "其他",
        ]

        parts = ["目标指标分析重点："]
        for cat in cat_order:
            items = by_cat.get(cat)
            if items:
                parts.append(f"  • {cat}：{'、'.join(items)}")
        parts.append(
            "请根据上述指标类别，在行为序列中生成相应的事件数据"
            "（参照提示词中的指标→行为事件映射规则），确保各指标可被后续分析计算。"
        )
        return "\n".join(parts)

    def _build_experiment_text(
        self, experiment: dict, groups: list[ExperimentGroup],
        metrics: list[str] | None = None,
    ) -> str:
        """构造提示词中的实验设置文本。"""
        parts = [f"测算模型：{experiment.get('model', 'ab_test')}"]
        if hypothesis := experiment.get("hypothesis"):
            parts.append(f"假设：{hypothesis}")
        parts.append("分组配置：")
        for g in groups:
            parts.append(
                f"  - {g.name} 组（{g.label or g.name}）：{g.description or '（无）'}，"
                f"用户数 {g.count}"
            )
        if metrics:
            parts.append("")
            parts.append(self._build_metrics_context(metrics))
        return "\n".join(parts)

    def _build_experiment_record(
        self,
        experiment: dict,
        groups: list[ExperimentGroup],
        resolved_metrics: list | None = None,
        rounds: int = 1,
    ) -> dict:
        """构造落盘 experiment 字段（含分组配置与指标选择，M1）。

        - metrics：勾选指标的 metric_id 列表（注册表解析后）；
        - metrics_snapshot：定义快照 [{metric_id, name, category}]，
          冻结当时展示信息，注册表后续变更不影响历史模拟复现；
        - rounds：模拟轮次（M2），指标引擎据此推导 by_round。
        旧模拟数据无这些字段时，分析层回退为计算全部可计算指标。
        """
        record = dict(experiment)
        record["groups"] = [g.model_dump() for g in groups]
        definitions = list(resolved_metrics or [])
        record["metrics"] = [d.metric_id for d in definitions]
        record["metrics_snapshot"] = [d.snapshot() for d in definitions]
        record["rounds"] = max(1, int(rounds))
        return record
