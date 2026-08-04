"""数据分析服务（Step 5 前半）。

职责：
- 指标计算：转化率（整体/分组/分阶段）、留存率、购买意愿分布（T4.1）；
- 显著性检验：分类指标用卡方检验，连续指标用 t 检验（T4.2）；
- 画像属性 × 转化交叉聚合，作为热力图数据源（T4.3）。
"""
from __future__ import annotations

import logging

import pandas as pd

from app.models.schemas import Analysis, Simulation

logger = logging.getLogger(__name__)


def compute_metrics(simulation: Simulation) -> dict:
    """计算核心指标并返回 analysis 数据字典。"""
    raise NotImplementedError("T4.1: 基于 users 行为序列聚合指标")


def significance_test(simulation: Simulation, metric: str = "conversion") -> dict:
    """A/B 测试显著性检验，返回 {method, statistic, p_value, significant}。"""
    raise NotImplementedError("T4.2: scipy.stats.chi2_contingency / ttest_ind")


def cross_tab(simulation: Simulation) -> pd.DataFrame:
    """画像属性 × 转化 交叉表（热力图数据源）。"""
    raise NotImplementedError("T4.3: 关联画像与转化状态做交叉聚合")


def build_analysis(simulation: Simulation, suggestions: list[str] | None = None) -> Analysis:
    """汇总指标、检验结果与建议，产出 Analysis 模型。"""
    return Analysis(
        simulation_id=simulation.simulation_id,
        metrics=compute_metrics(simulation),
        suggestions=suggestions or [],
    )
