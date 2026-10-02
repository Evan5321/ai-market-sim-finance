"""AI 建议生成服务（Phase 4 T4.6）。

基于分析结果（指标 + 显著性 + 交叉聚合），调用 LLM 输出产品优化/商业策略建议。
LLM 不可用时降级为基于规则的建议。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.services.llm.prompts.manager import load_prompt
from app.services.llm.provider import LLMProvider
from app.services.llm.usage import record_usage

logger = logging.getLogger(__name__)


def _build_analysis_summary(analysis: dict[str, Any]) -> str:
    """从全量分析结果构造提示词中的分析摘要。"""
    lines: list[str] = []
    metrics = analysis.get("metrics", {})
    significance = analysis.get("significance", {})
    cross = analysis.get("cross", [])

    # 基础指标
    lines.append(f"整体转化率：{metrics.get('overall_conversion_rate', 0) * 100:.1f}%")
    lines.append(f"用户总数：{metrics.get('total_users', 0)}，转化数：{metrics.get('total_converted', 0)}")
    lines.append(f"平均行为事件数：{metrics.get('avg_events_per_user', 0)}")

    # 分组信息
    by_group = metrics.get("by_group", {})
    if by_group:
        lines.append("\n分组指标：")
        for g, stats in by_group.items():
            lines.append(f"  {g} 组：用户 {stats['total']}，转化 {stats['converted']}，转化率 {stats['rate'] * 100:.1f}%")

    # 显著性检验
    if significance.get("p_value") is not None:
        sig_text = "显著 (p<0.05)" if significance.get("significant") else "不显著 (p≥0.05)"
        lines.append(f"\n显著性检验（{sig_text}）：p={significance.get('p_value', 'N/A')}")

    # 漏斗
    by_stage = metrics.get("by_stage", {})
    if by_stage:
        lines.append("\n转化漏斗：")
        for stage, count in by_stage.items():
            lines.append(f"  {stage}: {count}")

    # 属性交叉
    if cross:
        lines.append("\n画像属性交叉分析（部分）：")
        for row in cross[:8]:
            lines.append(f"  {row['attribute']}={row['value']}: {row['rate'] * 100:.1f}% ({row['converted']}/{row['total']})")

    result = "\n".join(lines)
    logger.debug("[suggestion] 分析摘要长度: %d 字符", len(result))
    return result


def _strip_markdown(text: str) -> str:
    """去除 LLM 输出中可能包裹的 markdown 代码块标记。"""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    return text.strip()


def _parse_suggestions(text: str) -> list[str]:
    """解析 LLM 输出的 suggestions JSON 数组。"""
    cleaned = _strip_markdown(text)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "suggestions" in data:
            return data["suggestions"]
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        # 尝试提取 JSON 对象
        match = re.search(r'\{.*"suggestions".*\}', cleaned, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
                return data.get("suggestions", [])
            except (json.JSONDecodeError, TypeError):
                pass
        # 尝试分行提取列表
        lines = [l.strip().lstrip("- ") for l in cleaned.split("\n") if l.strip()]
        return lines if len(lines) >= 2 else []
    return []


def _fallback_suggestions(
    metrics: dict[str, Any],
    significance: dict[str, Any],
) -> list[str]:
    """LLM 不可用时的降级建议。"""
    suggestions: list[str] = []
    by_group = metrics.get("by_group", {})
    overall_rate = metrics.get("overall_conversion_rate", 0)
    total_converted = metrics.get("total_converted", 0)
    total_users = metrics.get("total_users", 0)

    # 基于转化率
    if overall_rate < 0.3:
        suggestions.append("转化率偏低，建议优化用户引导流程，减少流失节点。")
    elif overall_rate > 0.7:
        suggestions.append("转化率表现优秀，可考虑拓展更多高级功能以提升客单价。")
    else:
        suggestions.append("转化率处于中等水平，建议聚焦高转化画像群体进行精细化运营。")

    # 基于分组差异
    if significance.get("significant") and "A" in by_group and "B" in by_group:
        better_group = max(by_group, key=lambda g: by_group[g]["rate"])
        suggestions.append(f"A/B 测试显示 {better_group} 组转化率显著更高（p<0.05），建议将该组方案推广至全量用户。")

    # 基于用户数
    if total_users < 10:
        suggestions.append("样本量较少，建议扩大模拟规模以提高分析结果的信度和效度。")

    # 通用商业建议
    if total_converted < total_users:
        suggestions.append("存在未转化用户，建议通过邮件召回、个性化推荐等方式进行二次触达。")

    return suggestions


def generate_suggestions(
    analysis: dict[str, Any],
    provider: LLMProvider | None = None,
) -> list[str]:
    """生成 AI 建议。

    优先使用 LLM 生成，不可用时降级为规则建议。

    Args:
        analysis: full_analysis() 的输出
        provider: LLM Provider（可选，为 None 或不可用时直接降级）

    Returns:
        建议列表（3~5 条）
    """
    analysis_summary = _build_analysis_summary(analysis)

    if provider is None:
        logger.info("[suggestion] 无 LLM Provider，使用降级建议")
        return _fallback_suggestions(
            analysis.get("metrics", {}),
            analysis.get("significance", {}),
        )

    try:
        user_prompt = load_prompt("suggestion", analysis_summary=analysis_summary)
        result = provider.complete(
            system="你是一名资深产品与商业策略顾问，请按要求输出 JSON。",
            user=user_prompt,
            max_tokens=1024,
            temperature=0.7,
        )

        # 记录用量
        record_usage(
            vendor=provider.vendor,
            model=provider.model,
            step="suggestion",
            result=result,
        )

        suggestions = _parse_suggestions(result.text)
        if suggestions:
            logger.info("[suggestion] LLM 生成 %d 条建议", len(suggestions))
            return suggestions

        logger.warning("[suggestion] LLM 输出解析为空，使用降级建议")
    except Exception as e:
        logger.error("[suggestion] LLM 调用失败: %s，使用降级建议", e)

    return _fallback_suggestions(
        analysis.get("metrics", {}),
        analysis.get("significance", {}),
    )