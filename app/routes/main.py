"""5 步流程页面路由（Step1~Step5 页面渲染）。"""
from flask import Blueprint, render_template

bp = Blueprint("main", __name__)


@bp.route("/")
def step1_entry():
    """Step 1：选择入口（构建虚拟产品 / 提出商业问题）。"""
    return render_template("step1_entry.html", step="entry")


@bp.route("/step2")
def step2_input():
    """Step 2：输入产品参数或商业问题 + 选择测算模型。"""
    return render_template("step2_input.html", step="input")


@bp.route("/step3")
def step3_persona():
    """Step 3：生成用户画像（属性调查 + 生成/复用）。"""
    return render_template("step3_persona.html", step="persona")


@bp.route("/step4")
def step4_simulation():
    """Step 4：模拟交互（指标调查 + 分组/轮次配置）。"""
    return render_template("step4_simulation.html", step="simulation")


@bp.route("/step5")
def step5_analysis():
    """Step 5：数据分析 + 图表 + AI 建议。"""
    return render_template("step5_analysis.html", step="analysis")
