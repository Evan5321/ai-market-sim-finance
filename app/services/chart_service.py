"""图表生成服务（Step 5 后半）：pyecharts 封装。

- 图表类型可注册扩展（设计原则 2）；
- 产出可内嵌 HTML（render_embed）或 PNG 文件（render）。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def line_chart(title: str, categories: list[str], series: dict[str, list[float]]) -> Any:
    """折线图：如留存率随时间变化、A/B 组指标对比。"""
    raise NotImplementedError("T4.4: pyecharts Line")


def heatmap(title: str, x_labels: list[str], y_labels: list[str], data: list[list[float]]) -> Any:
    """热力图：画像属性 × 转化率。"""
    raise NotImplementedError("T4.4: pyecharts HeatMap")


def pie(title: str, data: list[tuple[str, float]]) -> Any:
    """饼图：转化状态分布等。"""
    raise NotImplementedError("T4.4: pyecharts Pie")


def bar_chart(title: str, categories: list[str], series: dict[str, list[float]]) -> Any:
    """柱状图：分组指标对比。"""
    raise NotImplementedError("T4.5: pyecharts Bar")


def funnel(title: str, data: list[tuple[str, float]]) -> Any:
    """漏斗图：分阶段转化。"""
    raise NotImplementedError("T4.5: pyecharts Funnel")


def render_embed(chart: Any) -> str:
    """渲染为可内嵌页面的 HTML 字符串。"""
    raise NotImplementedError("T4.4: chart.render_embed()")


def render_to_file(chart: Any, path: Path) -> Path:
    """渲染为 PNG 文件（导出用）。"""
    raise NotImplementedError("T5.7: chart.render(path) 或截图")
