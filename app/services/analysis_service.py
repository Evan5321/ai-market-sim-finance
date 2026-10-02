"""数据分析服务（Phase 4）。

职责：
- T4.1：指标计算：转化率（整体/分组/分阶段）、留存率、购买意愿分布
- T4.2：显著性检验：卡方检验（分类）+ t 检验（连续）
- T4.3：画像属性 × 转化交叉聚合（热力图数据源）
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import Any

from app.models.schemas import PersonaProfile, Simulation
from app.services import storage_service as storage
from app.services.llm.provider import LLMProvider

logger = logging.getLogger(__name__)


# ========== T4.1 指标计算 ==========

def compute_metrics(simulation: Simulation) -> dict[str, Any]:
    """计算核心指标并返回结构化结果。

    Args:
        simulation: 模拟交互数据（包含分组、用户行为序列、转化状态）

    Returns:
        {
            "overall_conversion_rate": float,
            "by_group": {"A": {"total": int, "converted": int, "rate": float}, ...},
            "by_stage": {"visit": int, "trial": int, "purchase": int, ...},
            "retention_rate": float,
            "purchase_intention": {"high": int, "medium": int, "low": int},
            "avg_events_per_user": float,
            "total_users": int,
            "total_converted": int,
        }
    """
    users = simulation.users
    total = len(users)
    if total == 0:
        return _empty_metrics()

    # 分组统计
    by_group: dict[str, dict] = {}
    for u in users:
        g = u.group or "unknown"
        if g not in by_group:
            by_group[g] = {"total": 0, "converted": 0}
        by_group[g]["total"] += 1
        if u.conversion:
            by_group[g]["converted"] += 1

    for g, stats in by_group.items():
        stats["rate"] = round(stats["converted"] / stats["total"], 4) if stats["total"] else 0.0

    # 整体转化率
    total_converted = sum(1 for u in users if u.conversion)
    overall_rate = round(total_converted / total, 4) if total else 0.0

    # 分阶段漏斗
    stage_counts: dict[str, int] = {}
    for u in users:
        events = [e.event for e in u.behavior_sequence]
        # 访客：至少 1 次 view
        if any("view" in e.lower() for e in events):
            stage_counts["visit"] = stage_counts.get("visit", 0) + 1
        # 试用：包含 start_trial/start_trial
        if any("trial" in e.lower() for e in events):
            stage_counts["trial"] = stage_counts.get("trial", 0) + 1
        # 转化：conversion=true
        if u.conversion:
            stage_counts["purchase"] = stage_counts.get("purchase", 0) + 1
        # 流失：包含 abandon/trial_expired 或未转化
        if not u.conversion or any("abandon" in e.lower() or "expired" in e.lower() for e in events):
            stage_counts["churn"] = stage_counts.get("churn", 0) + 1

    # 留存率（简易：试用后未流失的比例）
    trial_users = sum(1 for u in users if any("trial" in e.lower() for e in [e.event for e in u.behavior_sequence]))
    retained = sum(1 for u in users if u.conversion and not any(
        "abandon" in e.lower() or "expired" in e.lower() for e in [e.event for e in u.behavior_sequence]
    ))
    retention_rate = round(retained / trial_users, 4) if trial_users else 0.0

    # 购买意愿分布（按转化阶段归类）
    intention_map = {"high": 0, "medium": 0, "low": 0}
    for u in users:
        if u.conversion:
            intention_map["high"] += 1
        elif any("trial" in e.lower() for e in [e.event for e in u.behavior_sequence]):
            intention_map["medium"] += 1
        else:
            intention_map["low"] += 1

    # 平均行为事件数
    total_events = sum(len(u.behavior_sequence) for u in users)
    avg_events = round(total_events / total, 2) if total else 0.0

    return {
        "overall_conversion_rate": overall_rate,
        "by_group": by_group,
        "by_stage": stage_counts,
        "retention_rate": retention_rate,
        "purchase_intention": intention_map,
        "avg_events_per_user": avg_events,
        "total_users": total,
        "total_converted": total_converted,
    }


def _empty_metrics() -> dict[str, Any]:
    return {
        "overall_conversion_rate": 0.0,
        "by_group": {},
        "by_stage": {},
        "retention_rate": 0.0,
        "purchase_intention": {"high": 0, "medium": 0, "low": 0},
        "avg_events_per_user": 0.0,
        "total_users": 0,
        "total_converted": 0,
    }


# ========== T4.2 显著性检验 ==========

def chi_square_test(
    group_a: dict[str, int],
    group_b: dict[str, int],
) -> dict[str, Any]:
    """卡方检验：比较 A/B 组转化差异。

    Args:
        group_a: {"converted": N, "total": M}
        group_b: {"converted": N, "total": M}

    Returns:
        {"chi2": float, "p_value": float, "significant": bool}
    """
    try:
        from scipy.stats import chi2_contingency

        # 样本量不足时跳过检验（避免期望频数为零导致计算失败）
        a_total = group_a.get("total", 0)
        b_total = group_b.get("total", 0)
        if a_total < 2 or b_total < 2:
            logger.info("[analysis] 样本量不足（A=%s, B=%s），跳过卡方检验", a_total, b_total)
            return {"chi2": 0.0, "p_value": 1.0, "significant": False}

        observed = [
            [group_a.get("converted", 0), a_total - group_a.get("converted", 0)],
            [group_b.get("converted", 0), b_total - group_b.get("converted", 0)],
        ]
        chi2, p_value, dof, expected = chi2_contingency(observed)
        return {
            "chi2": float(round(chi2, 4)),
            "p_value": float(round(p_value, 4)),
            "significant": bool(p_value < 0.05),
        }
    except ImportError:
        logger.warning("[analysis] scipy 未安装，卡方检验跳过")
        return {"chi2": 0.0, "p_value": 1.0, "significant": False}
    except Exception as e:
        logger.error("[analysis] 卡方检验失败: %s", e)
        return {"chi2": 0.0, "p_value": 1.0, "significant": False}


def t_test(
    group_a_values: list[float],
    group_b_values: list[float],
) -> dict[str, Any]:
    """独立样本 t 检验：比较两组连续指标差异。

    Returns:
        {"t_stat": float, "p_value": float, "significant": bool}
    """
    try:
        from scipy.stats import ttest_ind

        t_stat, p_value = ttest_ind(group_a_values, group_b_values, equal_var=False)
        return {
            "t_stat": float(round(t_stat, 4)),
            "p_value": float(round(p_value, 4)),
            "significant": bool(p_value < 0.05),
        }
    except ImportError:
        logger.warning("[analysis] scipy 未安装，t 检验跳过")
        return {"t_stat": 0.0, "p_value": 1.0, "significant": False}
    except Exception as e:
        logger.error("[analysis] t 检验失败: %s", e)
        return {"t_stat": 0.0, "p_value": 1.0, "significant": False}


# ========== T4.3 画像属性 × 转化交叉聚合 ==========

def cross_aggregation(
    simulation: Simulation,
    persona_profile: PersonaProfile | None = None,
) -> list[dict[str, Any]]:
    """计算画像属性 × 转化率的交叉聚合（热力图数据源）。

    按每种属性的每个取值统计用户数和转化率。
    若无画像数据，则仅按分组聚合。

    Returns:
        [{"attribute": "年龄", "value": "28", "total": N, "converted": N, "rate": float}, ...]
    """
    # 建立 user_id → conversion 映射
    user_conversion: dict[str, bool] = {u.user_id: u.conversion for u in simulation.users}

    if not persona_profile:
        # 无画像时按分组统计
        return _group_only_aggregation(simulation)

    rows: list[dict[str, Any]] = []
    attr_value_map: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(lambda: {"total": 0, "converted": 0}))

    for p in persona_profile.personas:
        uid = p.user_id
        if uid not in user_conversion:
            continue  # 跳过不在模拟中的画像用户
        converted = user_conversion[uid]
        for attr_key, attr_val in p.attributes.items():
            val_str = str(attr_val)
            attr_value_map[attr_key][val_str]["total"] += 1
            if converted:
                attr_value_map[attr_key][val_str]["converted"] += 1

    for attr, value_dict in attr_value_map.items():
        for val, stats in value_dict.items():
            rate = round(stats["converted"] / stats["total"], 4) if stats["total"] else 0.0
            rows.append({
                "attribute": attr,
                "value": val,
                "total": stats["total"],
                "converted": stats["converted"],
                "rate": rate,
            })

    return rows


def _group_only_aggregation(simulation: Simulation) -> list[dict[str, Any]]:
    """仅按分组聚合（无画像时的降级方案）。"""
    by_group: dict[str, dict] = {}
    for u in simulation.users:
        g = u.group or "unknown"
        if g not in by_group:
            by_group[g] = {"total": 0, "converted": 0}
        by_group[g]["total"] += 1
        if u.conversion:
            by_group[g]["converted"] += 1

    rows = []
    for g, stats in by_group.items():
        rate = round(stats["converted"] / stats["total"], 4) if stats["total"] else 0.0
        rows.append({
            "attribute": "分组",
            "value": g,
            "total": stats["total"],
            "converted": stats["converted"],
            "rate": rate,
        })
    return rows


# ========== 高级分析：全量分析 ==========

def full_analysis(
    simulation_id: str,
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """对一次模拟交互执行全量分析。

    流程：
    1. 加载模拟数据
    2. 加载关联画像（如存在）
    3. 计算指标（T4.1）
    4. 显著性检验（T4.2）
    5. 交叉聚合（T4.3）
    6. 生成 AI 建议（T4.6）

    Returns:
        {"simulation_id": str, "metrics": {...}, "significance": {...},
         "cross": [...], "suggestions": [...], "charts": {...}}
    """
    path = storage.simulation_path(simulation_id)
    data = storage.load_json(path)
    if data is None:
        raise FileNotFoundError(f"模拟数据不存在: {simulation_id}")

    simulation = Simulation(**data)

    # 加载画像
    persona_profile = None
    if simulation.profile_id:
        try:
            p_data = storage.load_json(storage.persona_path(simulation.profile_id))
            if p_data:
                persona_profile = PersonaProfile(**p_data)
        except Exception as e:
            logger.warning("[analysis] 加载画像失败: %s", e)

    # 指标计算
    metrics = compute_metrics(simulation)

    # 显著性检验（分组间卡方检验）
    by_group = metrics.get("by_group", {})
    significance = {}
    if "A" in by_group and "B" in by_group:
        significance = chi_square_test(by_group["A"], by_group["B"])

    # 交叉聚合
    cross = cross_aggregation(simulation, persona_profile)

    result: dict[str, Any] = {
        "simulation_id": simulation_id,
        "metrics": metrics,
        "significance": significance,
        "cross": cross,
        "charts": {},
    }

    # AI 建议（T4.6）
    try:
        from app.services.suggestion_service import generate_suggestions
        suggestions = generate_suggestions(result, provider=provider)
        result["suggestions"] = suggestions
    except Exception as e:
        logger.warning("[analysis] 建议生成失败（降级为空）: %s", e)
        result["suggestions"] = []

    return result