"""指标注册表（EP-1）：声明式指标定义的加载、校验与查询。

- 指标定义全部为 JSON 数据（data/metric_registry/<分类>.json），禁止在定义中写代码逻辑；
- 加载期 fail-fast：任何非法条目直接抛 MetricsRegistryError，并带文件与指标上下文；
- 查询 API 供 Step 4 渲染、Simulation 落盘（M1）与 M2 计算引擎共同使用。

字段规范见 docs/METRICS_LAYER_DESIGN.md §3.1；新增指标 = 追加一条 JSON 条目，零 Python 改动。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

SCHEMA_FILE = "_schema.json"

# ---- 校验白名单（扩展规范：新增枚举值须在此登记，属 EP-1/EP-3 维护动作）----
ALLOWED_CATEGORIES: tuple[str, ...] = (
    "growth", "engagement", "finance", "satisfaction", "pmf",
)
_CATEGORY_ORDER = {key: index for index, key in enumerate(ALLOWED_CATEGORIES)}
ALLOWED_AGGREGATIONS: tuple[str, ...] = (
    "count", "sum", "mean", "median", "rate", "nps", "distinct_users", "retention",
)
ALLOWED_CHARTS: tuple[str, ...] = (
    "bar_compare", "line_trend", "distribution", "summary_card",
)
ALLOWED_DIRECTIONS: tuple[str, ...] = ("higher_better", "lower_better")
ALLOWED_TESTS: tuple[str, ...] = ("auto", "chi2", "t", "none")
ALLOWED_VALUE_TYPES: tuple[str, ...] = ("int", "float", "bool", "string", "count")
ALLOWED_THRESHOLD_OPS: tuple[str, ...] = (">=", ">", "<", "<=")

_METRIC_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class MetricsRegistryError(RuntimeError):
    """指标注册表加载/校验失败（fail-fast）。"""


@dataclass(frozen=True)
class MetricDefinition:
    """单条指标定义（来自注册表 JSON，运行期只读）。"""

    metric_id: str
    name: str
    category: str
    step4_label: str
    description: str
    default_selected: bool
    schema_version: int
    source: dict[str, Any]
    aggregation: dict[str, Any]
    comparison: dict[str, Any]
    display: dict[str, Any]

    def snapshot(self) -> dict[str, Any]:
        """落盘用快照：仅保留展示所需字段，注册表后续变更不影响历史模拟。"""
        return {
            "metric_id": self.metric_id,
            "name": self.name,
            "category": self.category,
        }


@dataclass(frozen=True)
class MetricCategory:
    """指标分类（对应注册表的一个分类文件）。"""

    key: str
    label: str
    icon: str
    color: str
    metrics: tuple[MetricDefinition, ...]


class MetricRegistry:
    """指标注册表：加载 data/metric_registry/ 下全部分类文件。

    同一实例内数据只读；文件变更后调用 reload() 重新加载。
    """

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        self._categories: tuple[MetricCategory, ...] = ()
        self._metrics: dict[str, MetricDefinition] = {}
        self._by_label: dict[str, MetricDefinition] = {}
        self._load()

    # ---------- 加载与校验 ----------

    def _load(self) -> None:
        categories: list[MetricCategory] = []
        metrics: dict[str, MetricDefinition] = {}
        by_label: dict[str, MetricDefinition] = {}

        if not self.base_dir.is_dir():
            raise MetricsRegistryError(
                f"指标注册表目录不存在: {self.base_dir.resolve()}"
            )

        files = sorted(
            path for path in self.base_dir.glob("*.json")
            if path.name != SCHEMA_FILE
        )
        if not files:
            raise MetricsRegistryError(
                f"指标注册表目录为空（未找到任何分类文件）: {self.base_dir.resolve()}"
            )

        for path in files:
            file_label = f"注册表文件 {path.name}"
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise MetricsRegistryError(f"{file_label} 不是合法 JSON: {exc}") from exc
            if not isinstance(raw, dict):
                raise MetricsRegistryError(f"{file_label} 根节点必须是 JSON 对象")

            schema_version = _require_int(raw, "schema_version", file_label)
            category = _require_str(raw, "category", file_label)
            if category not in ALLOWED_CATEGORIES:
                raise MetricsRegistryError(
                    f"{file_label}: 非法分类 '{category}'，允许值: {ALLOWED_CATEGORIES}"
                )
            cat_label = _require_str(raw, "label", file_label)
            icon = str(raw.get("icon", ""))
            color = str(raw.get("color", "secondary"))
            raw_metrics = raw.get("metrics")
            if not isinstance(raw_metrics, list) or not raw_metrics:
                raise MetricsRegistryError(f"{file_label}: metrics 必须是非空数组")

            defs: list[MetricDefinition] = []
            for index, item in enumerate(raw_metrics):
                where = f"{file_label} 第 {index + 1} 条指标"
                if not isinstance(item, dict):
                    raise MetricsRegistryError(f"{where}: 必须是 JSON 对象")
                definition = _validate_metric(item, where, category, schema_version)

                if definition.metric_id in metrics:
                    raise MetricsRegistryError(
                        f"{where}: metric_id '{definition.metric_id}' 重复"
                        f"（已存在于 {metrics[definition.metric_id].name}）"
                    )
                if definition.step4_label in by_label:
                    raise MetricsRegistryError(
                        f"{where}: step4_label '{definition.step4_label}' 重复"
                        f"（已属于 {by_label[definition.step4_label].metric_id}）"
                    )
                defs.append(definition)
                metrics[definition.metric_id] = definition
                by_label[definition.step4_label] = definition

            categories.append(
                MetricCategory(
                    key=category, label=cat_label,
                    icon=icon, color=color, metrics=tuple(defs),
                )
            )

        # 分类按固定顺序输出，未知分类排在末尾，保证模板渲染稳定
        categories.sort(key=lambda c: _CATEGORY_ORDER.get(c.key, len(_CATEGORY_ORDER)))
        self._categories = tuple(categories)
        self._metrics = metrics
        self._by_label = by_label
        logger.info(
            "[metrics] 注册表加载完成：%d 个分类，%d 个指标（%s）",
            len(self._categories), len(metrics), self.base_dir,
        )

    def reload(self) -> None:
        """重新加载注册表（文件变更后使用）。"""
        self._load()

    # ---------- 查询 API ----------

    @property
    def categories(self) -> tuple[MetricCategory, ...]:
        """全部分类（按固定顺序），供 Step 4 渲染。"""
        return self._categories

    @property
    def metrics(self) -> dict[str, MetricDefinition]:
        """全部指标，键为 metric_id。"""
        return dict(self._metrics)

    def get(self, metric_id: str) -> MetricDefinition | None:
        """按 metric_id 查询；不存在返回 None。"""
        return self._metrics.get(metric_id)

    def resolve_with_unknown(
        self, items: list[str],
    ) -> tuple[list[MetricDefinition], list[str]]:
        """把 metric_id / step4_label 列表解析为定义。

        返回 (已知定义列表, 未知名单)。未知名单保留原样交回调用方
        （提示词仍可使用，但不会写入落盘的 metrics 字段）。
        """
        known: list[MetricDefinition] = []
        unknown: list[str] = []
        for item in items:
            text = str(item).strip()
            if not text:
                continue
            definition = self._metrics.get(text) or self._by_label.get(text)
            if definition is None:
                unknown.append(text)
                logger.warning("[metrics] 未注册的指标，已忽略落盘: %s", text)
            elif definition not in known:
                known.append(definition)
        return known, unknown

    def resolve(self, items: list[str]) -> list[MetricDefinition]:
        """仅返回已知定义（未知项记录警告并忽略）。"""
        return self.resolve_with_unknown(items)[0]

    def snapshot(self, definitions: list[MetricDefinition]) -> list[dict[str, Any]]:
        """构造落盘 metrics_snapshot。"""
        return [definition.snapshot() for definition in definitions]


# ---------- 单例访问 ----------


@lru_cache
def get_registry() -> MetricRegistry:
    """按配置返回注册表单例（应用启动时调用以 fail-fast）。"""
    settings = get_settings()
    return MetricRegistry(settings.metric_registry_dir)


def reset_registry_cache() -> None:
    """清空注册表缓存（测试 / 注册表文件变更后使用）。"""
    get_registry.cache_clear()


# ---------- 校验辅助 ----------


def _require_str(raw: dict[str, Any], key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MetricsRegistryError(f"{where}: 缺少或非法的字段 '{key}'（需非空字符串）")
    return value.strip()


def _require_int(raw: dict[str, Any], key: str, where: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise MetricsRegistryError(f"{where}: 缺少或非法的字段 '{key}'（需整数）")
    return value


def _require_enum(raw: dict[str, Any], key: str, allowed: tuple[str, ...], where: str) -> str:
    value = raw.get(key)
    if value not in allowed:
        raise MetricsRegistryError(
            f"{where}: 字段 '{key}' 取值 '{value}' 非法，允许值: {allowed}"
        )
    return str(value)


def _validate_metric(
    item: dict[str, Any], where: str, category: str, schema_version: int,
) -> MetricDefinition:
    """校验单条指标定义并构造 MetricDefinition（fail-fast）。"""
    metric_id = _require_str(item, "metric_id", where)
    if not _METRIC_ID_RE.match(metric_id):
        raise MetricsRegistryError(
            f"{where}: metric_id '{metric_id}' 不符合小写蛇形命名规范"
        )

    name = _require_str(item, "name", where)
    step4_label = item.get("step4_label") or name
    if not isinstance(step4_label, str) or not step4_label.strip():
        raise MetricsRegistryError(f"{where}: step4_label 必须是非空字符串")
    step4_label = step4_label.strip()

    source = item.get("source")
    if not isinstance(source, dict):
        raise MetricsRegistryError(f"{where}: 缺少 source 对象")
    _require_str(source, "provider", where)
    event_types = source.get("event_types")
    if (
        not isinstance(event_types, list)
        or not event_types
        or not all(isinstance(event, str) and event for event in event_types)
    ):
        raise MetricsRegistryError(f"{where}: source.event_types 必须是非空字符串数组")
    value_type = source.get("value_type")
    if value_type is not None and value_type not in ALLOWED_VALUE_TYPES:
        raise MetricsRegistryError(
            f"{where}: source.value_type '{value_type}' 非法，允许值: {ALLOWED_VALUE_TYPES}"
        )

    aggregation = item.get("aggregation")
    if not isinstance(aggregation, dict):
        raise MetricsRegistryError(f"{where}: 缺少 aggregation 对象")
    _require_enum(aggregation, "type", ALLOWED_AGGREGATIONS, f"{where} aggregation")

    comparison = item.get("comparison")
    if not isinstance(comparison, dict):
        raise MetricsRegistryError(f"{where}: 缺少 comparison 对象")
    _require_enum(
        comparison, "direction", ALLOWED_DIRECTIONS, f"{where} comparison"
    )
    test = comparison.get("test", "auto")
    if test not in ALLOWED_TESTS:
        raise MetricsRegistryError(
            f"{where} comparison: comparison.test '{test}' 非法，允许值: {ALLOWED_TESTS}"
        )
    min_sample = comparison.get("min_sample", 30)
    if isinstance(min_sample, bool) or not isinstance(min_sample, int) or min_sample < 0:
        raise MetricsRegistryError(f"{where}: comparison.min_sample 需为非负整数")

    display = item.get("display")
    if not isinstance(display, dict):
        raise MetricsRegistryError(f"{where}: 缺少 display 对象")
    _require_enum(display, "chart", ALLOWED_CHARTS, f"{where} display")
    thresholds = display.get("thresholds", [])
    if not isinstance(thresholds, list):
        raise MetricsRegistryError(f"{where} display: thresholds 必须是数组")
    for index, threshold in enumerate(thresholds):
        t_where = f"{where} display.thresholds[{index}]"
        if not isinstance(threshold, dict):
            raise MetricsRegistryError(f"{t_where}: 必须是 JSON 对象")
        _require_enum(threshold, "op", ALLOWED_THRESHOLD_OPS, t_where)
        if isinstance(threshold.get("value"), bool) or not isinstance(
            threshold.get("value"), (int, float)
        ):
            raise MetricsRegistryError(f"{t_where}: value 需为数字")
        _require_str(threshold, "label", t_where)

    default_selected = item.get("default_selected", False)
    if not isinstance(default_selected, bool):
        raise MetricsRegistryError(f"{where}: default_selected 必须是布尔值")

    return MetricDefinition(
        metric_id=metric_id,
        name=name,
        category=category,
        step4_label=step4_label,
        description=str(item.get("description", "")),
        default_selected=default_selected,
        schema_version=schema_version,
        source=source,
        aggregation=aggregation,
        comparison=comparison,
        display=display,
    )
