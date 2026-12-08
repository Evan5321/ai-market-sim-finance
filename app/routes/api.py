"""JSON API：画像/模拟数据生成、复用、导出、用量统计。"""
import json

from flask import Blueprint, jsonify, request

from app.services.persona_service import PersonaService

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    """健康检查。"""
    return jsonify({"status": "ok"})


# ---- 用户画像（Step 3）----
@bp.post("/persona/generate")
def persona_generate():
    """生成用户画像（JSON API，供脚本或外部调用）。"""
    from app.config import get_settings
    from app.models.project import Project
    from app.services import storage_service
    from app.services.llm.provider import LLMError, get_default_provider

    data = request.get_json(silent=True) or {}

    entry_type = data.get("entry_type", "build_product")
    if entry_type not in ("build_product", "business_question"):
        return jsonify({"error": "entry_type 仅支持 build_product / business_question"}), 400

    project_input = data.get("project_input") or data.get("input") or {}
    if not isinstance(project_input, dict):
        return jsonify({"error": "project_input 必须是 JSON 对象"}), 400

    attributes = data.get("attributes") or []
    if not isinstance(attributes, list):
        return jsonify({"error": "attributes 必须是数组"}), 400

    try:
        persona_count = int(data.get("persona_count", 10))
    except (TypeError, ValueError):
        persona_count = 10
    persona_count = max(1, min(50, persona_count))

    project = Project(
        project_id=storage_service.new_id("PRJ"),
        entry_type=entry_type,
        input=project_input,
        config={"measurement_model": data.get("measurement_model", "ab_test")},
        llm_vendor=get_settings().llm_default_vendor,
    )

    try:
        storage_service.save_json(
            storage_service.project_path(project.project_id),
            project.model_dump(mode="json"),
        )
        profile = PersonaService(provider=get_default_provider()).generate(
            project,
            persona_count=persona_count,
            selected_attributes=[
                str(item).strip() for item in attributes if str(item).strip()
            ],
        )
    except LLMError as exc:
        return jsonify({"error": f"LLM 调用失败: {exc}"}), 502
    except Exception as exc:  # pragma: no cover - 防御性兜底
        return jsonify({"error": str(exc)}), 500

    return jsonify({"profile": profile.model_dump(mode="json")})


@bp.get("/persona/list")
def persona_list():
    """本地画像库列表（供用户画像浏览器选择复用）。"""
    service = PersonaService()
    try:
        profiles = service.list_all()
        return jsonify({"profiles": profiles})
    except Exception as e:  # pragma: no cover - 防御性兜底
        return jsonify({"error": str(e)}), 500


@bp.post("/persona/reuse")
def persona_reuse():
    """复用已保存的画像（不产生 LLM 调用）。"""
    data = request.get_json(silent=True) or {}
    profile_id = data.get("profile_id")
    if not profile_id:
        return jsonify({"error": "缺少 profile_id"}), 400
    service = PersonaService()
    try:
        profile = service.reuse(profile_id)
        return jsonify({"profile": profile.model_dump()})
    except FileNotFoundError:
        return jsonify({"error": f"画像不存在: {profile_id}"}), 404
    except Exception as e:  # pragma: no cover - 防御性兜底
        return jsonify({"error": str(e)}), 500


# ---- 模拟交互（Step 4）----
import threading
import uuid
from datetime import datetime

# 全局进度存储（单进程内存，生产环境应换 Redis）
_sim_progress_store: dict[str, dict] = {}


@bp.post("/simulation/run")
def simulation_run():
    """运行模拟交互（基于画像 + 分组配置 + 指标）。"""
    data = request.get_json(silent=True) or {}
    profile_id = data.get("profile_id", "").strip()
    if not profile_id:
        return jsonify({"error": "缺少 profile_id"}), 400

    from app.services.llm.provider import get_default_provider
    from app.services.simulation_service import SimulationService

    try:
        provider = get_default_provider()
        svc = SimulationService(provider=provider)
        simulation = svc.run(
            project_id=data.get("project_id") or "api",
            profile_id=profile_id,
            experiment=data.get("experiment") or {},
            metrics=data.get("metrics"),
            rounds=int(data.get("rounds", 1)),
        )
        return jsonify({"simulation": simulation.model_dump(mode="json")})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.post("/simulation/reuse")
def simulation_reuse():
    """复用已保存的模拟数据。"""
    data = request.get_json(silent=True) or {}
    simulation_id = data.get("simulation_id")
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400
    from app.services.simulation_service import SimulationService

    svc = SimulationService()
    try:
        simulation = svc.reuse(simulation_id)
        return jsonify({"simulation": simulation.model_dump(mode="json")})
    except FileNotFoundError:
        return jsonify({"error": f"模拟数据不存在: {simulation_id}"}), 404
    except Exception as e:  # pragma: no cover - 防御性兜底
        return jsonify({"error": str(e)}), 500


@bp.post("/simulation/start-async")
def simulation_start_async():
    """异步启动模拟，立即返回 task_id。

    请求体（JSON）同 /simulation/run。
    客户端轮询 /api/simulation/progress?task_id=<task_id> 获取进度。
    完成后 progress 中的 simulation_id 字段指向结果。
    """
    data = request.get_json(silent=True) or {}
    profile_id = data.get("profile_id", "").strip()
    if not profile_id:
        return jsonify({"error": "缺少 profile_id"}), 400

    task_id = uuid.uuid4().hex[:12]
    _sim_progress_store[task_id] = {
        "done": 0,
        "total": 1,  # 初始值
        "percent": 0.0,
        "completed": False,
        "error": None,
        "simulation_id": None,
        "started_at": datetime.now().isoformat(),
    }

    def _run_in_thread():
        from app.services.llm.provider import get_default_provider
        from app.services.simulation_service import SimulationService

        try:
            provider = get_default_provider()
            svc = SimulationService(provider=provider)

            def progress_cb(done: int, total: int):
                percent = (done / total * 100) if total else 0.0
                _sim_progress_store[task_id].update({
                    "done": done,
                    "total": total,
                    "percent": round(percent, 1),
                })

            simulation = svc.run(
                project_id=data.get("project_id") or "api",
                profile_id=profile_id,
                experiment=data.get("experiment") or {},
                metrics=data.get("metrics"),
                rounds=int(data.get("rounds", 1)),
                progress_cb=progress_cb,
            )
            _sim_progress_store[task_id].update({
                "done": 1,
                "total": 1,
                "percent": 100.0,
                "completed": True,
                "simulation_id": simulation.simulation_id,
            })
        except Exception as e:
            _sim_progress_store[task_id].update({
                "completed": True,
                "error": str(e),
            })

    thread = threading.Thread(target=_run_in_thread, daemon=True)
    thread.start()

    return jsonify({
        "task_id": task_id,
        "status_endpoint": f"/api/simulation/progress?task_id={task_id}",
    })


@bp.get("/simulation/progress")
def simulation_progress():
    """轮询异步模拟的进度。"""
    task_id = request.args.get("task_id", "").strip()
    if not task_id or task_id not in _sim_progress_store:
        return jsonify({"error": "无效的 task_id"}), 404

    return jsonify({"progress": _sim_progress_store[task_id]})


# ---- 分析与图表（Step 5）----
@bp.get("/analysis")
def analysis():
    """返回模拟数据的分析结果（指标 + 显著性 + 交叉聚合 + 建议）。"""
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400

    from app.services.analysis_service import full_analysis

    try:
        result = full_analysis(simulation_id)
        return jsonify(result)
    except FileNotFoundError:
        return jsonify({"error": f"模拟数据不存在: {simulation_id}"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.get("/analysis/charts")
def analysis_charts():
    """返回模拟数据的图表 HTML。"""
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400

    from app.services.analysis_service import full_analysis
    from app.services.chart_service import render_all_charts

    try:
        analysis = full_analysis(simulation_id)
        charts = render_all_charts(
            analysis.get("metrics", {}),
            analysis.get("cross", []),
        )
        return jsonify({"charts": charts})
    except FileNotFoundError:
        return jsonify({"error": f"模拟数据不存在: {simulation_id}"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.get("/metrics/computed")
def metrics_computed():
    """按所选指标返回计算结果（Step 5 指标分析卡片数据源，M3）。

    参数：simulation_id（必填）、metric_ids（逗号分隔，可省略；
    省略时按模拟落盘指标计算，旧数据回退注册表全量）。
    """
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400

    metric_ids_param = (request.args.get("metric_ids") or "").strip()
    metric_ids = [m.strip() for m in metric_ids_param.split(",") if m.strip()]

    from app.services.metrics.engine import MetricEngine

    try:
        results = MetricEngine().compute(simulation_id, metric_ids=metric_ids or None)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:  # pragma: no cover - 防御性兜底
        return jsonify({"error": str(e)}), 500
    return jsonify({"results": [r.to_dict() for r in results]})


@bp.get("/metrics/selector")
def metrics_selector():
    """返回 Step 5 指标选择器数据（分类筛选 + 偏好记忆用，M3）。"""
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400

    from app.services.metrics.engine import MetricEngine

    try:
        return jsonify(MetricEngine().selector_metrics(simulation_id))
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:  # pragma: no cover - 防御性兜底
        return jsonify({"error": str(e)}), 500


@bp.get("/usage")
def usage():
    """Token 用量统计（分厂商/分步骤/预估费用）。"""
    from app.services.llm.usage import get_usage_summary

    try:
        summary = get_usage_summary()
        return jsonify(summary)
    except Exception as e:  # pragma: no cover
        return jsonify({"error": str(e)}), 500


# ---- 导出（T5.7）----
@bp.get("/export/json")
def export_json():
    """导出模拟数据 + 分析结果为 JSON 文件。"""
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400

    from app.services.simulation_service import SimulationService
    from app.services.analysis_service import full_analysis

    try:
        simulation = SimulationService().reuse(simulation_id)
        analysis = full_analysis(simulation_id)
        payload = {
            "simulation": simulation.model_dump(mode="json"),
            "analysis": analysis,
        }
        from flask import Response
        return Response(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str),
            mimetype="application/json",
            headers={"Content-Disposition": f"attachment; filename={simulation_id}_export.json"},
        )
    except FileNotFoundError:
        return jsonify({"error": f"模拟数据不存在: {simulation_id}"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.get("/export/csv")
def export_csv():
    """导出模拟用户行为数据为 CSV 文件。"""
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        return jsonify({"error": "缺少 simulation_id"}), 400

    import csv
    import io
    from app.services.simulation_service import SimulationService

    try:
        simulation = SimulationService().reuse(simulation_id)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["user_id", "group", "conversion", "conversion_stage", "event", "timestamp", "detail"])
        for u in simulation.users:
            if not u.behavior_sequence:
                writer.writerow([u.user_id, u.group, u.conversion, u.conversion_stage or "", "", "", ""])
            for e in u.behavior_sequence:
                writer.writerow([
                    u.user_id, u.group, u.conversion, u.conversion_stage or "",
                    e.event, e.timestamp.isoformat() if hasattr(e.timestamp, 'isoformat') else str(e.timestamp),
                    json.dumps(e.detail, ensure_ascii=False) if e.detail else "",
                ])
        from flask import Response
        return Response(
            buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename={simulation_id}_users.csv"},
        )
    except FileNotFoundError:
        return jsonify({"error": f"模拟数据不存在: {simulation_id}"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ---- LLM 厂商设置（T5.8）----
@bp.get("/settings/llm")
def llm_settings():
    """返回当前 LLM 配置（不暴露 API Key）。"""
    from app.config import get_settings

    s = get_settings()
    vendor = s.llm_default_vendor
    vendors = ["deepseek", "siliconflow", "openai", "anthropic", "gemini"]

    # 检查各厂商是否已配置 API Key
    vendor_status = {}
    for v in vendors:
        key_attr = f"{v}_api_key"
        model_attr = f"{v}_model"
        key_val = getattr(s, key_attr, "")
        vendor_status[v] = {
            "configured": bool(key_val),
            "model": getattr(s, model_attr, ""),
            "is_active": v == vendor,
        }

    return jsonify({
        "current_vendor": vendor,
        "vendors": vendor_status,
    })


@bp.post("/settings/llm/test")
def llm_connectivity_test():
    """对当前激活厂商发起一次最小请求，验证 Key / 模型 / 网络是否可用。"""
    import time

    from app.services.llm.provider import LLMError, get_default_provider

    try:
        provider = get_default_provider()
    except Exception as exc:  # Key 未配置、厂商不支持等
        return jsonify({"ok": False, "error": str(exc)}), 400

    started = time.perf_counter()
    try:
        result = provider.complete(
            system="你是连通性测试助手。",
            user="只回复两个字母：OK",
            max_tokens=16,
            temperature=0,
        )
    except LLMError as exc:
        return jsonify({
            "ok": False,
            "vendor": provider.vendor,
            "model": provider.model,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "error": f"{type(exc).__name__}: {exc}",
        }), 502
    except Exception as exc:
        return jsonify({
            "ok": False,
            "vendor": provider.vendor,
            "model": provider.model,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "error": str(exc),
        }), 500

    usage = getattr(result, "usage", None)
    return jsonify({
        "ok": True,
        "vendor": provider.vendor,
        "model": provider.model,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "reply": (result.text or "").strip()[:100],
        "usage": {
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens,
        } if usage else None,
    })
