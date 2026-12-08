"""指标计算引擎（M2）。

输入：MetricDefinition（注册表）+ DataProvider 上下文；
输出：MetricResult（渲染 / 导出 / Power BI 三方共同消费）。

扩展规范：
- 新增指标定义（EP-1）→ 零改动即可计算；
- 新增前置数据（EP-2）→ 实现 DataProvider 并注册；
- 新增聚合算子 / 检验方式（EP-3）→ 在 AGGREGATORS / 检验分发处登记。
"""
from __future__ import annotations

import logging
import math
import statistics
from collections import defaultdict
from typing import Any

from app.models.schemas import Simulation
from app.services import storage_service as storage
from app.services.metrics.extractors import Observation, extract_observations
from app.services.metrics.providers import MetricContext, get_provider
from app.services.metrics.registry import MetricDefinition, MetricRegistry, get_registry
from app.services.metrics.results import MetricResult

logger = logging.getLogger(__name__)

# 聚合算子白名单中需要数值观测的类型（缺值观测会被跳过）
_VALUE_AGGREGATIONS = {"sum", "mean", "median", "nps"}
# auto 检验分发：比例类用卡方，连续类用 t 检验
_CHI2_AGGREGATIONS = {"rate", "distinct_users"}


class MetricEngine:
    """指标计算引擎：注册表驱动，逐指标隔离失败（单块降级）。"""

    def __init__(self, registry: MetricRegistry | None = None) -> None:
        self.registry = registry or get_registry()

    # ---------- 对外 API ----------

    def compute(
        self,
        simulation_id: str,
        metric_ids: list[str] | None = None,
    ) -> list[MetricResult]:
        """计算指定模拟的指标结果。

        指标来源优先级：显式 metric_ids > 模拟落盘 experiment.metrics >
        注册表全量回退（旧模拟数据，见设计文档 §3.3）。

        单个指标计算异常会被捕获为 warnings，不影响其他指标。
        """
        simulation = self._load_simulation(simulation_id)

        if metric_ids:
            definitions, unknown = self.registry.resolve_with_unknown(metric_ids)
            if unknown:
                logger.warning("[metrics] 未注册的指标已跳过: %s", unknown)
        else:
            definitions = self._definitions_from_experiment(simulation)

        results: list[MetricResult] = []
        for definition in definitions:
            try:
                results.append(self._compute_one(definition, simulation))
            except Exception as exc:  # noqa: BLE001 - 单指标失败隔离
                logger.exception("[metrics] 指标 %s 计算失败", definition.metric_id)
                results.append(
                    MetricResult(
                        metric_id=definition.metric_id,
                        name=definition.name,
                        category=definition.category,
                        unit=definition.aggregation.get("unit", ""),
                        agg_type=definition.aggregation.get("type", ""),
                        chart=definition.display.get("chart", "summary_card"),
                        decimal=int(definition.display.get("decimal", 2)),
                        direction=definition.comparison.get(
                            "direction", "higher_better"
                        ),
                        warnings=[f"计算失败: {exc}"],
                    )
                )
        return results

    def selector_metrics(self, simulation_id: str) -> dict[str, Any]:
        """构造 Step 5 指标选择器数据（M3）。

        优先使用模拟落盘的 metrics_snapshot（冻结当时的选择）；
        旧模拟无记录时回退为注册表全量，source 标记 registry_fallback。
        """
        simulation = self._load_simulation(simulation_id)
        experiment = simulation.experiment or {}
        snapshot = experiment.get("metrics_snapshot")
        if isinstance(snapshot, list) and snapshot:
            metrics = [
                {
                    "metric_id": item.get("metric_id", ""),
                    "name": item.get("name", item.get("metric_id", "")),
                    "category": item.get("category", ""),
                }
                for item in snapshot
                if isinstance(item, dict) and item.get("metric_id")
            ]
            if metrics:
                return {"source": "experiment", "metrics": metrics}

        metrics = [
            {"metric_id": d.metric_id, "name": d.name, "category": d.category}
            for d in self.registry.metrics.values()
        ]
        return {"source": "registry_fallback", "metrics": metrics}

    # ---------- 内部实现 ----------

    def _load_simulation(self, simulation_id: str) -> Simulation:
        data = storage.load_json(storage.simulation_path(simulation_id))
        if data is None:
            raise FileNotFoundError(f"模拟数据不存在: {simulation_id}")
        return Simulation(**data)

    def _definitions_from_experiment(
        self, simulation: Simulation
    ) -> list[MetricDefinition]:
        saved_ids = (simulation.experiment or {}).get("metrics")
        if isinstance(saved_ids, list) and saved_ids:
            definitions, unknown = self.registry.resolve_with_unknown(
                [str(item) for item in saved_ids]
            )
            if unknown:
                logger.warning("[metrics] 落盘指标中存在未注册项: %s", unknown)
            if definitions:
                return definitions
        # 旧模拟 / 无有效指标 → 注册表全量回退
        return list(self.registry.metrics.values())

    def _compute_one(
        self, definition: MetricDefinition, simulation: Simulation
    ) -> MetricResult:
        provider = get_provider(definition.source.get("provider", ""))
        context = MetricContext(simulation=simulation)

        result = MetricResult(
            metric_id=definition.metric_id,
            name=definition.name,
            category=definition.category,
            unit=definition.aggregation.get("unit", ""),
            agg_type=definition.aggregation.get("type", ""),
            chart=definition.display.get("chart", "summary_card"),
            decimal=int(definition.display.get("decimal", 2)),
            direction=definition.comparison.get("direction", "higher_better"),
        )

        if provider is None:
            result.warnings.append(
                f"依赖 Provider '{definition.source.get('provider')}' 未注册，无法计算"
            )
            return result
        if not provider.is_available(context):
            result.warnings.append("前置依赖数据不可用（无模拟用户）")
            return result

        users = provider.provide(context).users
        observations = extract_observations(definition, users)

        if not observations:
            result.warnings.append(
                "缺少事件类型: " + ", ".join(definition.source.get("event_types", []))
            )
            return self._finalize(result, definition, {}, simulation, users)

        # 分组聚合
        by_group: dict[str, dict[str, Any]] = {}
        users_by_group: dict[str, list] = defaultdict(list)
        for user in users:
            users_by_group[user.group or "unknown"].append(user)
        for group_name, group_users in users_by_group.items():
            group_obs = [o for o in observations if o.group == group_name]
            by_group[group_name] = self._aggregate(
                definition, group_obs, group_users
            )

        overall = self._aggregate(definition, observations, users)
        result.overall = overall
        result.by_group = by_group

        # 分轮聚合（仅当模拟记录了 rounds 才可推导轮次归属）
        result.by_round = self._aggregate_by_round(definition, simulation, users)

        # 取值分布（distribution 图表数据源）
        result.distribution = self._distribution(definition, observations)

        return self._finalize(result, definition, by_group, simulation, users)

    # ---------- 聚合 ----------

    def _aggregate(
        self,
        definition: MetricDefinition,
        observations: list[Observation],
        users_in_scope: list,
    ) -> dict[str, Any]:
        """聚合一组观测为 {"value", "sample_size"}。"""
        agg_type = definition.aggregation.get("type", "count")
        aggregator = AGGREGATORS.get(agg_type)
        if aggregator is None:
            raise ValueError(f"未知聚合算子: {agg_type}")
        return aggregator(definition, observations, users_in_scope)

    def _aggregate_by_round(
        self, definition: MetricDefinition, simulation: Simulation, users: list
    ) -> dict[str, dict[str, Any]]:
        rounds = (simulation.experiment or {}).get("rounds")
        if not isinstance(rounds, int) or rounds <= 1:
            return {}
        users_per_round = sum(
            g.get("count", 0) for g in (simulation.experiment or {}).get("groups", [])
        )
        if users_per_round <= 0:
            return {}

        by_round: dict[str, dict[str, Any]] = {}
        for round_index in range(1, rounds + 1):
            lo = (round_index - 1) * users_per_round + 1
            hi = round_index * users_per_round
            round_users = [
                u for u in users if _uid_number(u.user_id) is not None
                and lo <= _uid_number(u.user_id) <= hi
            ]
            if not round_users:
                continue
            round_users_set = {u.user_id for u in round_users}
            round_obs = extract_observations(definition, round_users)
            round_obs = [o for o in round_obs if o.user_id in round_users_set]
            by_round[str(round_index)] = self._aggregate(
                definition, round_obs, round_users
            )
        return by_round

    def _distribution(
        self, definition: MetricDefinition, observations: list[Observation]
    ) -> dict[str, int] | None:
        if definition.display.get("chart") != "distribution":
            return None
        values = [
            o.value for o in observations
            if o.value is not None
        ]
        if not values:
            return None
        counts: dict[str, int] = defaultdict(int)
        for value in values:
            counts[str(value)] += 1
        if len(counts) > 20:  # 高基数不构成有效分布
            return None
        return dict(sorted(counts.items()))

    # ---------- 检验与解读 ----------

    def _finalize(
        self,
        result: MetricResult,
        definition: MetricDefinition,
        by_group: dict[str, dict[str, Any]],
        simulation: Simulation,
        users: list,
    ) -> MetricResult:
        result.interpretation = self._interpret(definition, result)
        result.significance = self._significance(definition, by_group, simulation)
        if result.significance and result.low_sample is False:
            result.low_sample = self._is_low_sample(definition, by_group, simulation)
        return result

    def _interpret(
        self, definition: MetricDefinition, result: MetricResult
    ) -> dict[str, Any]:
        interpretation: dict[str, Any] = {
            "threshold_label": None, "delta": None, "delta_label": None,
        }
        if result.has_value:
            for threshold in definition.display.get("thresholds", []):
                if _match_threshold(threshold, result.overall.get("value")):
                    interpretation["threshold_label"] = threshold.get("label")
                    break

        group_values = {
            g: stats.get("value") for g, stats in result.by_group.items()
            if stats.get("value") is not None
        }
        if "A" in group_values and "B" in group_values:
            delta = round(group_values["B"] - group_values["A"], 4)
            interpretation["delta"] = delta
            interpretation["delta_label"] = f"{delta:+.{result.decimal}f}"
        return interpretation

    def _significance(
        self,
        definition: MetricDefinition,
        by_group: dict[str, dict[str, Any]],
        simulation: Simulation,
    ) -> dict[str, Any] | None:
        if "A" not in by_group or "B" not in by_group:
            return None

        agg_type = definition.aggregation.get("type", "count")
        test = definition.comparison.get("test", "auto")
        if test == "none":
            return None
        if test == "auto":
            test = "chi2" if agg_type in _CHI2_AGGREGATIONS else "t"

        if test == "chi2":
            counts = self._chi2_counts(definition, by_group)
            if counts is None:
                return None
            from app.services.analysis_service import chi_square_test

            return _clean_significance(chi_square_test(counts["A"], counts["B"]), "chi2")

        # t 检验：按用户构造连续观测序列
        series = self._per_user_series(definition, simulation)
        values_a = series.get("A", [])
        values_b = series.get("B", [])
        if not values_a or not values_b:
            return None
        from app.services.analysis_service import t_test

        return _clean_significance(t_test(values_a, values_b), "t")

    def _chi2_counts(
        self, definition: MetricDefinition, by_group: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, int]] | None:
        """构造卡方检验的 {converted, total} 计数；无法构造时返回 None。"""
        agg = definition.aggregation
        if "numerator_events" in agg and "denominator_events" in agg:
            counts = {}
            for group, stats in by_group.items():
                converted = stats.get("numerator_users")
                total = stats.get("denominator_users")
                if converted is None or not total:
                    return None
                counts[group] = {"converted": converted, "total": total}
            return counts

        # 常规比例：converted=positive 用户数，total=样本量
        counts = {}
        for group, stats in by_group.items():
            total = stats.get("sample_size", 0)
            positive = stats.get("positive_users")
            if positive is None or not total:
                return None
            counts[group] = {"converted": positive, "total": total}
        return counts

    def _per_user_series(
        self, definition: MetricDefinition, simulation: Simulation
    ) -> dict[str, list[float]]:
        """t 检验用：按用户聚合观测值为连续序列。"""
        agg_type = definition.aggregation.get("type", "count")
        value_field = definition.source.get("value_field")
        users_by_group: dict[str, list[float]] = defaultdict(list)
        for user in simulation.users:
            values: list[float] = []
            for event in user.behavior_sequence:
                if event.event not in set(definition.source.get("event_types") or []):
                    continue
                if value_field:
                    from app.services.metrics.extractors import dig_value

                    raw = dig_value(event.detail, value_field)
                    if isinstance(raw, bool):
                        values.append(1.0 if raw else 0.0)
                    elif isinstance(raw, (int, float)):
                        values.append(float(raw))
                else:
                    values.append(1.0)  # 事件计数

            if not values:
                continue
            if agg_type == "sum":
                users_by_group[user.group or "unknown"].append(sum(values))
            elif agg_type in ("mean", "median"):
                users_by_group[user.group or "unknown"].append(
                    statistics.mean(values)
                )
            else:  # nps / 其他：按用户取均值
                users_by_group[user.group or "unknown"].append(
                    statistics.mean(values)
                )
        return users_by_group

    def _is_low_sample(
        self,
        definition: MetricDefinition,
        by_group: dict[str, dict[str, Any]],
        simulation: Simulation,
    ) -> bool:
        min_sample = int(definition.comparison.get("min_sample", 30))
        if min_sample <= 0 or "A" not in by_group or "B" not in by_group:
            return False
        sizes = []
        for group in ("A", "B"):
            stats = by_group[group]
            sizes.append(stats.get("sample_size") or stats.get("denominator_users") or 0)
        return min(sizes) < min_sample


# ========== 聚合算子（EP-3 登记处） ==========


def _numeric_values(observations: list[Observation]) -> list[float]:
    values = []
    for obs in observations:
        if isinstance(obs.value, bool):
            values.append(1.0 if obs.value else 0.0)
        elif isinstance(obs.value, (int, float)):
            values.append(float(obs.value))
    return values


def _positive_user_count(
    definition: MetricDefinition, observations: list[Observation]
) -> int | None:
    """比例类指标的 positive 用户数（卡方检验 / 解读用）。"""
    agg = definition.aggregation
    if "numerator_events" in agg:
        users = {
            o.user_id for o in observations if o.event in set(agg["numerator_events"])
        }
        return len(users)
    values = [o.value for o in observations]
    if values and all(isinstance(v, bool) for v in values):
        return sum(1 for v in values if v)
    threshold = agg.get("threshold")
    if threshold is not None:
        return sum(
            1 for v in values
            if isinstance(v, (int, float)) and not isinstance(v, bool)
            and v >= threshold
        )
    # 事件发生率：有事件的用户数
    return len({o.user_id for o in observations})


def _agg_rate(
    definition: MetricDefinition, observations: list[Observation], users_in_scope: list
) -> dict[str, Any]:
    agg = definition.aggregation

    # 购物车放弃类：分子 / 分母事件对
    if "numerator_events" in agg and "denominator_events" in agg:
        num_users = {o.user_id for o in observations if o.event in set(agg["numerator_events"])}
        den_users = {o.user_id for o in observations if o.event in set(agg["denominator_events"])}
        if not den_users:
            return {"value": None, "sample_size": 0,
                    "warnings": ["分母事件无观测（denominator_events）"]}
        return {
            "value": round(len(num_users & den_users) / len(den_users), 4),
            "sample_size": len(den_users),
            "numerator_users": len(num_users & den_users),
            "denominator_users": len(den_users),
            "positive_users": len(num_users & den_users),
        }

    values = [o.value for o in observations]
    # 布尔率（如 PMF）：true 占比，分母为全部观测
    if values and all(isinstance(v, bool) for v in values):
        positive = sum(1 for v in values if v)
        return {
            "value": round(positive / len(values), 4),
            "sample_size": len(values),
            "positive_users": positive,
        }
    # 阈值率（如 CSAT）：value >= threshold 占比
    threshold = agg.get("threshold")
    if threshold is not None:
        numeric = _numeric_values(observations)
        if not numeric:
            return {"value": None, "sample_size": 0, "warnings": ["无可计算的数值观测"]}
        positive = sum(1 for v in numeric if v >= threshold)
        return {
            "value": round(positive / len(numeric), 4),
            "sample_size": len(numeric),
            "positive_users": positive,
        }
    # 事件发生率：有任一匹配事件的用户 ÷ 范围内用户
    total = len(users_in_scope)
    if total == 0:
        return {"value": None, "sample_size": 0, "warnings": ["分母为 0"]}
    positive = len({o.user_id for o in observations})
    return {
        "value": round(positive / total, 4),
        "sample_size": total,
        "positive_users": positive,
    }


def _agg_nps(
    definition: MetricDefinition, observations: list[Observation], users_in_scope: list
) -> dict[str, Any]:
    values = [v for v in _numeric_values(observations) if 0 <= v <= 10]
    if not values:
        return {"value": None, "sample_size": 0, "warnings": ["缺少 0-10 分的 NPS 观测"]}
    promoters = sum(1 for v in values if v >= 9)
    detractors = sum(1 for v in values if v <= 6)
    return {
        "value": round((promoters - detractors) / len(values) * 100, 2),
        "sample_size": len(values),
        "positive_users": promoters,
    }


def _agg_retention(
    definition: MetricDefinition, observations: list[Observation], users_in_scope: list
) -> dict[str, Any]:
    """试用留存：trial 且转化且未流失 ÷ trial 用户。"""
    trial_users = {
        o.user_id for o in observations if "trial" in o.event.lower()
    }
    if not trial_users:
        return {"value": None, "sample_size": 0, "warnings": ["缺少试用（trial）事件"]}
    conversion_map = {u.user_id: u.conversion for u in users_in_scope}
    churn_users = {
        o.user_id for o in observations
        if "abandon" in o.event.lower() or "expired" in o.event.lower()
    }
    retained = sum(
        1 for uid in trial_users
        if conversion_map.get(uid) and uid not in churn_users
    )
    return {
        "value": round(retained / len(trial_users), 4),
        "sample_size": len(trial_users),
        "positive_users": retained,
    }


def _make_counting_aggregator(kind: str):
    def _aggregate(
        definition: MetricDefinition, observations: list[Observation], users_in_scope: list
    ) -> dict[str, Any]:
        if kind == "count":
            return {"value": len(observations), "sample_size": len(users_in_scope)}
        if kind == "distinct_users":
            return {
                "value": len({o.user_id for o in observations}),
                "sample_size": len(users_in_scope),
                "positive_users": len({o.user_id for o in observations}),
            }
        values = _numeric_values(observations)
        if not values:
            return {"value": None, "sample_size": 0, "warnings": ["缺少数值观测"]}
        if kind == "sum":
            return {"value": round(sum(values), 4), "sample_size": len({
                o.user_id for o in observations if o.value is not None
            })}
        if kind == "mean":
            return {"value": round(statistics.mean(values), 4), "sample_size": len(values)}
        if kind == "median":
            return {
                "value": round(statistics.median(values), 4),
                "sample_size": len(values),
            }
        raise ValueError(kind)

    return _aggregate


AGGREGATORS: dict[str, Any] = {
    "count": _make_counting_aggregator("count"),
    "distinct_users": _make_counting_aggregator("distinct_users"),
    "sum": _make_counting_aggregator("sum"),
    "mean": _make_counting_aggregator("mean"),
    "median": _make_counting_aggregator("median"),
    "rate": _agg_rate,
    "nps": _agg_nps,
    "retention": _agg_retention,
}


# ========== 工具 ==========


def _clean_significance(payload: dict[str, Any], test: str) -> dict[str, Any]:
    """检验结果清洗：NaN/Inf 不是合法 JSON，替换为 0 / 不显著。

    样本量极小（如每组 1 个观测）时 scipy 可能返回 NaN p 值，
    直接 jsonify 会生成非法 JSON 导致前端解析失败。
    """
    payload["test"] = test
    for key in ("chi2", "t_stat"):
        value = payload.get(key)
        if isinstance(value, float) and not math.isfinite(value):
            payload[key] = 0.0
    p_value = payload.get("p_value")
    if not isinstance(p_value, (int, float)) or not math.isfinite(p_value):
        payload["p_value"] = 1.0
        payload["significant"] = False
    return payload


def _match_threshold(threshold: dict[str, Any], value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    op = threshold.get("op")
    target = threshold.get("value")
    if op == ">=":
        return value >= target
    if op == ">":
        return value > target
    if op == "<=":
        return value <= target
    if op == "<":
        return value < target
    return False


def _uid_number(user_id: str) -> int | None:
    digits = "".join(ch for ch in user_id if ch.isdigit())
    return int(digits) if digits else None
