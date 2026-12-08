"""指标分析层（Metrics Analysis Layer）。

设计文档：docs/METRICS_LAYER_DESIGN.md（EP-1~EP-6 扩展点索引）。

- M1：MetricRegistry（声明式指标定义的加载 / 校验 / 查询）
- M2：MetricEngine（计算引擎）+ extractors（观测抽取）+ providers（前置数据）
- M3：Step 5 指标分析卡片（见 routes/api.py 与 step5_analysis.html）
"""
from app.services.metrics.engine import MetricEngine
from app.services.metrics.providers import (
    DataProvider,
    MetricContext,
    get_provider,
    register_provider,
)
from app.services.metrics.registry import (
    MetricCategory,
    MetricDefinition,
    MetricRegistry,
    MetricsRegistryError,
    get_registry,
    reset_registry_cache,
)
from app.services.metrics.results import MetricResult

__all__ = [
    "DataProvider",
    "MetricCategory",
    "MetricContext",
    "MetricDefinition",
    "MetricEngine",
    "MetricRegistry",
    "MetricResult",
    "MetricsRegistryError",
    "get_provider",
    "get_registry",
    "register_provider",
    "reset_registry_cache",
]
