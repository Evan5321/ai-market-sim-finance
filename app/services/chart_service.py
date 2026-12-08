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
    from pyecharts.charts import Bar, Funnel, Grid, Line, Pie, Radar
    from pyecharts import options as opts
    from pyecharts.commons.utils import JsCode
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
    # dump_options 会还原 JsCode（如 tooltip formatter 函数）；with_quotes 会把函数包成字符串
    option = chart.dump_options().replace("</", "<\\/")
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


# 排行图最多展示的条目数（超出部分看下方交叉分析表），避免图表被压扁看不清
_RANK_MAX_ROWS = 24
# 转化率热力配色：由低到高（均保证在白色卡片上有足够对比度）
_RATE_COLORS = ["#4292c6", "#2c7fb8", "#1b6fa8", "#0d5490", "#08306b"]


def _rate_color(rate_pct: float) -> str:
    """按转化率（0~100）取热力配色，转化率越高颜色越深。"""
    if rate_pct >= 80:
        return _RATE_COLORS[4]
    if rate_pct >= 60:
        return _RATE_COLORS[3]
    if rate_pct >= 40:
        return _RATE_COLORS[2]
    if rate_pct >= 20:
        return _RATE_COLORS[1]
    return _RATE_COLORS[0]


def heatmap_attribute_conversion(cross_data: list[dict[str, Any]]) -> str:
    """画像属性 × 转化率：热力配色排行图。

    各属性有各自独立的取值集合，无法拼成规整矩阵（共用一条 x 轴会留下大片空白、
    轴标签互相重叠），因此改为按转化率降序的横向条形图：条长表示转化率，颜色深浅
    同样表达转化率高低，兼顾可读性与“热力”语义。

    Args:
        cross_data: analysis_service.cross_aggregation() 的输出

    Returns:
        HTML 代码。数据不足以生成时返回空字符串。
    """
    if not _check_pyecharts():
        return ""

    rows = [r for r in cross_data if r.get("total")]
    if not rows:
        return ""

    rows.sort(key=lambda r: (-float(r.get("rate") or 0.0), -int(r.get("total") or 0)))
    total_rows = len(rows)
    rows = rows[:_RANK_MAX_ROWS]

    labels: list[str] = []
    series_data: list[dict[str, Any]] = []
    for r in rows:
        full = f'{r["attribute"]} · {r["value"]}'
        labels.append(full if len(full) <= 26 else full[:25] + "…")
        rate_pct = round(float(r.get("rate") or 0.0) * 100, 1)
        series_data.append({
            "value": rate_pct,
            "full": full,
            "total": int(r.get("total") or 0),
            "converted": int(r.get("converted") or 0),
            "itemStyle": {"color": _rate_color(rate_pct)},
        })

    subtitle = "按转化率降序排列，颜色越深转化率越高"
    if total_rows > _RANK_MAX_ROWS:
        subtitle += f"（共 {total_rows} 项，仅展示前 {_RANK_MAX_ROWS} 项）"

    height = max(320, len(series_data) * 26 + 120)

    bar = (
        Bar()
        .add_xaxis(labels)
        .add_yaxis(
            series_name="转化率",
            y_axis=series_data,
            label_opts=opts.LabelOpts(
                position="right",
                formatter=JsCode("function (p) { return Number(p.value).toFixed(1) + '%'; }"),
            ),
            itemstyle_opts=opts.ItemStyleOpts(border_radius=[0, 4, 4, 0]),
        )
        .reversal_axis()
        .set_global_opts(
            title_opts=opts.TitleOpts(title="画像属性 × 转化率", subtitle=subtitle),
            xaxis_opts=opts.AxisOpts(
                name="转化率 (%)", min_=0, max_=100,
                axislabel_opts=opts.LabelOpts(formatter="{value}%"),
            ),
            yaxis_opts=opts.AxisOpts(
                name="属性 · 取值",
                is_inverse=True,  # 类目轴默认首项在底部，反转后最高转化率排在最上
                axislabel_opts=opts.LabelOpts(font_size=11),
                axisline_opts=opts.AxisLineOpts(is_show=False),
                axistick_opts=opts.AxisTickOpts(is_show=False),
            ),
            tooltip_opts=opts.TooltipOpts(
                trigger="item",
                formatter=JsCode(
                    "function (p) { var d = p.data;"
                    " return '<b>' + d.full + '</b><br/>转化率：' + d.value + '%'"
                    " + '<br/>转化数 / 用户数：' + d.converted + ' / ' + d.total; }"
                ),
            ),
        )
    )
    # 左侧留出类别标签空间（Bar 本身不支持设置 grid，需包一层 Grid）
    grid = Grid(init_opts=opts.InitOpts(width="100%", height=f"{height}px"))
    grid.add(bar, grid_opts=opts.GridOpts(
        pos_left="30%", pos_right="9%", pos_top=70, pos_bottom=70,
    ))
    return _render_fragment(grid)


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