"""JSON API：画像/模拟数据生成、复用、导出、用量统计。"""
from flask import Blueprint, jsonify, request

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    """健康检查。"""
    return jsonify({"status": "ok"})


# ---- 用户画像（Step 3）----
@bp.post("/persona/generate")
def persona_generate():
    """生成用户画像。"""
    # TODO(T2.2): 调用 PersonaService.generate()
    raise NotImplementedError("Phase 2 实现")


@bp.get("/persona/list")
def persona_list():
    """本地画像库列表。"""
    raise NotImplementedError("Phase 2 实现")


@bp.post("/persona/reuse")
def persona_reuse():
    """复用已保存的画像（不产生 LLM 调用）。"""
    raise NotImplementedError("Phase 2 实现")


# ---- 模拟交互（Step 4）----
@bp.post("/simulation/run")
def simulation_run():
    """运行模拟交互。"""
    raise NotImplementedError("Phase 3 实现")


@bp.post("/simulation/reuse")
def simulation_reuse():
    """复用已保存的模拟数据。"""
    raise NotImplementedError("Phase 3 实现")


# ---- 分析与图表（Step 5）----
@bp.get("/analysis")
def analysis():
    """返回指标与图表 HTML。"""
    raise NotImplementedError("Phase 4/5 实现")


@bp.get("/usage")
def usage():
    """Token 用量统计（分厂商/分项目）。"""
    raise NotImplementedError("Phase 6 实现")
