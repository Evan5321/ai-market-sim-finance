"""指标计算结果契约（M2）。

MetricResult 是渲染层（M3）、导出层（M4）与 Power BI 适配层（M5）
共同消费的唯一数据结构；字段只增不改，新增字段必须带默认值。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MetricResult:
    """单个指标的计算结果。"""

    metric_id: str
    name: str
    category: str
    unit: str = ""
    # 聚合算子类型（rate/sum/mean/...），前端按其渲染百分比等格式
    agg_type: str = ""
    chart: str = "summary_card"
    decimal: int = 2
    direction: str = "higher_better"
    # {"value": float|None, "sample_size": int}
    overall: dict[str, Any] | None = None
    # {"A": {"value": ..., "sample_size": ...}, ...}
    by_group: dict[str, dict[str, Any]] = field(default_factory=dict)
    # {"1": {"value": ..., "sample_size": ...}, ...}（仅当模拟记录了 rounds）
    by_round: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 取值分布（display.chart == distribution 时提供）
    distribution: dict[str, int] | None = None
    # {"test": "chi2|t", "p_value": float, "significant": bool} 或 None
    significance: dict[str, Any] | None = None
    # {"threshold_label": str|None, "delta": float|None, "delta_label": str|None}
    interpretation: dict[str, Any] = field(default_factory=dict)
    # 依赖缺失 / 数据不足 / 计算异常等可读提示
    warnings: list[str] = field(default_factory=list)
    # 组样本量低于 comparison.min_sample 时为 True，前端灰显显著性徽标
    low_sample: bool = False

    @property
    def has_value(self) -> bool:
        return self.overall is not None and self.overall.get("value") is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "name": self.name,
            "category": self.category,
            "unit": self.unit,
            "agg_type": self.agg_type,
            "chart": self.chart,
            "decimal": self.decimal,
            "direction": self.direction,
            "overall": self.overall,
            "by_group": self.by_group,
            "by_round": self.by_round,
            "distribution": self.distribution,
            "significance": self.significance,
            "interpretation": self.interpretation,
            "warnings": list(self.warnings),
            "low_sample": self.low_sample,
            "has_value": self.has_value,
        }
