"""图表渲染服务（Phase 4 T4.4/T4.5）。

使用 pyecharts 生成交互式 HTML 图表，嵌入 Step 5 页面。
图表类型：折线图、热力图、饼图、柱状图、漏斗图、雷达图。
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# ========== 尝试导入 pyecharts（运行时懒加载）==========
try:
    from pyecharts.charts import Bar, Funnel, HeatMap, Line, Pie, Radar
    from pyecharts import options as opts
    _PYECHARTS_AVAILABLE = True
except ImportError:
    _PYECHARTS_AVAILABLE = False
    logger.warning("[chart] pyecharts 未安装，图表将以空字符串占位")


# ========== 工具函数 ==========

def _pct_label(v: float) -> str:
    """将小数转为百分比字符串。"""
    return f"{v * 100:.1f}%"


def _check_pyecharts() -> bool:
    """检查 pyecharts 是否可用，不可用时记录警告。"""
    if not _PYECHARTS_AVAILABLE:
        logger.warning("[chart] pyecharts 不可用，跳过图表生成")
    return _PYECHARTS_AVAILABLE


def _render_fragment(chart) -> str:
    """渲染为可嵌入页面的片段（div + 内联初始化脚本）。

    pyecharts 的 ``render_embed()`` 会返回完整 HTML 文档（含 doctype/head/title），
    直接嵌入页面会造成非法嵌套，并在每张图重复加载 echarts 脚本。
    这里改为复用 ``chart_id`` / ``width`` / ``height`` 与导出的 option，
    由页面统一引入一次 echarts 后初始化各图表。
    """
    chart_id = chart.chart_id
    width = chart.width or "100%"
    height = chart.height or "360px"
    option = chart.dump_options_with_quotes().replace("</", "<\\/")
    return (
        f'<div id="{chart_id}" class="chart-container" '
        f'style="width: {width}; height: {height};"></div>'
        f"<script>(function () {{"
        f'var chart_{chart_id} = echarts.init('
        f'document.getElementById("{chart_id}"), "white", {{renderer: "canvas"}});'
        f"chart_{chart_id}.setOption({option});"
        f"}})();</script>"
    )


# ========== T4.4 核心图表 ==========

def line_chart_overall_conversion(metrics: dict[str, Any]) -> str:
    """折线图：A/B 组与整体转化率对比。

    Returns:
        pyecharts 渲染的 HTML（含 <div> + <script>），不可用时返回空字符串。
    """
    if not _check_pyecharts():
        return ""
    by_group = metrics.get("by_group", {})
    if not by_group:
        return ""

    groups = sorted(by_group.keys())
    rates = [by_group[g]["rate"] * 100 for g in groups]

    line = (
        Line(init_opts=opts.InitOpts(width="100%", height="360px"))
        .add_xaxis(groups)
        .add_yaxis("转化率 (%)", rates,
                     markpoint_opts=opts.MarkPointOpts(
                         data=[opts.MarkPointItem(type_="max", name="最大值"),
                               opts.MarkPointItem(type_="min", name="最小值")]),
                     label_opts=opts.LabelOpts(formatter="{c}%"))
        .set_global_opts(
            title_opts=opts.TitleOpts(title="A/B 组转化率对比", subtitle="整体 vs 分组"),
            xaxis_opts=opts.AxisOpts(name="分组"),
            yaxis_opts=opts.AxisOpts(name="转化率 (%)", max_=100,
                                     axislabel_opts=opts.LabelOpts(formatter="{value}%")),
            tooltip_opts=opts.TooltipOpts(trigger="axis"),
        )
    )
    return _render_fragment(line)


def pie_chart_conversion_distribution(metrics: dict[str, Any]) -> str:
    """饼图：购买意愿分布（高/中/低）。"""
    if not _check_pyecharts():
        return ""
    intention = metrics.get("purchase_intention", {})
    if not intention:
        return ""

    data_pair = [(label, count) for label, count in intention.items() if count > 0]
    if not data_pair:
        return ""

    pie = (
        Pie(init_opts=opts.InitOpts(width="100%", height="320px"))
        .add(
            series_name="购买意愿",
            data_pair=data_pair,
            radius=["35%", "60%"],
            label_opts=opts.LabelOpts(formatter="{b}: {c} ({d}%)"),
        )
        .set_global_opts(
            title_opts=opts.TitleOpts(title="购买意愿分布", subtitle="高 / 中 / 低"),
            legend_opts=opts.LegendOpts(orient="vertical", pos_left="left"),
        )
    )
    return _render_fragment(pie)


def heatmap_attribute_conversion(cross_data: list[dict[str, Any]]) -> str:
    """热力图：画像属性 × 转化率。

    Args:
        cross_data: analysis_service.cross_aggregation() 的输出

    Returns:
        HTML 代码（热力图）。数据不足以生成时返回空字符串。
    """
    if not _check_pyecharts():
        return ""
    if not cross_data:
        return ""

    # 提取属性名和取值
    attributes = sorted(set(r["attribute"] for r in cross_data))
    # 按属性分组取值
    attr_values: dict[str, list[str]] = {}
    for r in cross_data:
        attr_values.setdefault(r["attribute"], []).append(r["value"])

    if len(attributes) < 1:
        return ""

    # 构造热力图数据：每行为一个属性，列为各取值
    all_values: list[str] = []
    value_set: set[str] = set()
    for attr in attributes:
        for v in attr_values.get(attr, []):
            if v not in value_set:
                all_values.append(v)
                value_set.add(v)

    if not all_values:
        return ""

    # 构造 (属性索引, 取值索引, 转化率) 三元组
    heat_data: list[list] = []
    for r in cross_data:
        attr_idx = attributes.index(r["attribute"])
        val_idx = all_values.index(r["value"])
        heat_data.append([attr_idx, val_idx, round(r["rate"] * 100, 1)])

    hm = (
        HeatMap(init_opts=opts.InitOpts(width="100%", height=f"{max(300, len(attributes) * 60)}px"))
        .add_xaxis(all_values)
        .add_yaxis(
            series_name="转化率",
            yaxis_data=attributes,
            value=heat_data,
            label_opts=opts.LabelOpts(formatter="{c}%"),
        )
        .set_global_opts(
            title_opts=opts.TitleOpts(title="画像属性 × 转化率"),
            xaxis_opts=opts.AxisOpts(name="属性取值", axislabel_opts=opts.LabelOpts(rotate=30)),
            yaxis_opts=opts.AxisOpts(name="属性"),
            visualmap_opts=opts.VisualMapOpts(
                min_=0, max_=100,
                range_color=["#f0f9e8", "#bae4bc", "#7bccc4", "#2b8cbe", "#08589e"],
                is_show=True,
            ),
            tooltip_opts=opts.TooltipOpts(formatter="{b}<br/>{a}: {c}%"),
        )
    )
    return _render_fragment(hm)


# ========== T4.5 补充图表 ==========

def bar_chart_group_metrics(metrics: dict[str, Any]) -> str:
    """柱状图：各分组的核心指标对比（用户数、转化数、转化率）。"""
    if not _check_pyecharts():
        return ""
    by_group = metrics.get("by_group", {})
    if not by_group:
        return ""

    groups = sorted(by_group.keys())
    totals = [by_group[g]["total"] for g in groups]
    converted = [by_group[g]["converted"] for g in groups]
    rates = [by_group[g]["rate"] * 100 for g in groups]

    bar = (
        Bar(init_opts=opts.InitOpts(width="100%", height="360px"))
        .add_xaxis(groups)
        .add_yaxis("用户数", totals, stack="stack1")
        .add_yaxis("转化数", converted, stack="stack1")
        .add_yaxis("转化率 (%)", rates,
                   label_opts=opts.LabelOpts(formatter="{c}%"),
                   itemstyle_opts=opts.ItemStyleOpts(color="#ee6666"))
        .set_global_opts(
            title_opts=opts.TitleOpts(title="分组指标对比"),
            xaxis_opts=opts.AxisOpts(name="分组"),
            yaxis_opts=opts.AxisOpts(name="数量"),
            legend_opts=opts.LegendOpts(pos_bottom="0"),
        )
    )
    return _render_fragment(bar)


def funnel_chart_conversion_stage(metrics: dict[str, Any]) -> str:
    """漏斗图：转化漏斗（访客 → 试用 → 购买 → 流失）。"""
    if not _check_pyecharts():
        return ""
    by_stage = metrics.get("by_stage", {})
    if not by_stage:
        return ""

    # 按漏斗顺序排列
    stage_order = ["visit", "trial", "purchase", "churn"]
    stage_labels = {"visit": "访客", "trial": "试用", "purchase": "购买", "churn": "流失"}
    funnel_data = []
    for key in stage_order:
        count = by_stage.get(key, 0)
        if count > 0:
            funnel_data.append((stage_labels.get(key, key), count))

    if not funnel_data:
        return ""

    funnel = (
        Funnel(init_opts=opts.InitOpts(width="100%", height="400px"))
        .add(
            series_name="转化漏斗",
            data_pair=funnel_data,
            label_opts=opts.LabelOpts(formatter="{b}: {c}"),
            tooltip_opts=opts.TooltipOpts(trigger="item", formatter="{a}<br/>{b}: {c}"),
        )
        .set_global_opts(
            title_opts=opts.TitleOpts(title="转化漏斗", subtitle="用户转化路径"),
            legend_opts=opts.LegendOpts(pos_bottom="0"),
        )
    )
    return _render_fragment(funnel)


def radar_chart_multi_dimension(metrics: dict[str, Any]) -> str:
    """雷达图：多维度指标评估（转化率、留存率、活跃度、参与度）。"""
    if not _check_pyecharts():
        return ""

    # 从 metrics 中提取维度指标
    overall_rate = metrics.get("overall_conversion_rate", 0) * 100
    retention_rate = metrics.get("retention_rate", 0) * 100
    # 平均事件数转为活跃度打分（0~100）
    avg_events = metrics.get("avg_events_per_user", 0)
    activity_score = min(100, avg_events * 20)
    # 购买意愿 "high" 占比
    intention = metrics.get("purchase_intention", {})
    high_intention = intention.get("high", 0)
    total = metrics.get("total_users", 0) or 1
    intention_rate = high_intention / total * 100

    radar = (
        Radar(init_opts=opts.InitOpts(width="100%", height="400px"))
        .add_schema(
            schema=[
                opts.RadarIndicatorItem(name="转化率", max_=100),
                opts.RadarIndicatorItem(name="留存率", max_=100),
                opts.RadarIndicatorItem(name="活跃度", max_=100),
                opts.RadarIndicatorItem(name="购买意愿", max_=100),
            ]
        )
        .add("评估值", [round(overall_rate, 1), round(retention_rate, 1),
                        round(activity_score, 1), round(intention_rate, 1)],
             color="#5470c6",
             label_opts=opts.LabelOpts(is_show=True))
        .set_global_opts(
            title_opts=opts.TitleOpts(title="多维度指标评估"),
            legend_opts=opts.LegendOpts(pos_bottom="0"),
        )
    )
    return _render_fragment(radar)


# ========== 批量渲染 ==========

def render_all_charts(
    metrics: dict[str, Any],
    cross_data: list[dict[str, Any]],
) -> dict[str, str]:
    """渲染所有图表，返回 HTML 代码字典。

    Returns:
        {"line": str, "pie": str, "heatmap": str, "bar": str, "funnel": str, "radar": str}
    """
    logger.info("[chart] 开始渲染 %d 个图表", 6 if _PYECHARTS_AVAILABLE else 0)
    return {
        "line": line_chart_overall_conversion(metrics),
        "pie": pie_chart_conversion_distribution(metrics),
        "heatmap": heatmap_attribute_conversion(cross_data),
        "bar": bar_chart_group_metrics(metrics),
        "funnel": funnel_chart_conversion_stage(metrics),
        "radar": radar_chart_multi_dimension(metrics),
    }