"""测试项目管理蓝图：新建、打开、导出、自动保存与撤销。"""
from __future__ import annotations

import json
import logging
from io import BytesIO

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from app.routes.project_context import activate_test_project, STEP_ENDPOINTS
from app.services import test_project_service

logger = logging.getLogger(__name__)

bp = Blueprint("projects", __name__)


@bp.get("/")
def dashboard():
    projects = [test_project_service.summary(item) for item in test_project_service.list_all()]
    return render_template(
        "projects.html",
        projects=projects,
        active_id=session.get("test_project_id"),
        step=None,
    )


@bp.post("/projects")
def create():
    name = request.form.get("name", "")
    description = request.form.get("description", "")
    try:
        project = test_project_service.create(name, description)
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("projects.dashboard"))

    activate_test_project(project)
    flash(f"测试项目「{project['name']}」已创建", "success")
    return redirect(url_for("main.step1_entry"))


@bp.get("/projects/<project_id>/open")
def open_project(project_id: str):
    project = test_project_service.get(project_id)
    if not project:
        abort(404)
    activate_test_project(project)
    step = int(project.get("current_step", 1))
    endpoint = STEP_ENDPOINTS.get(step, "main.step1_entry")
    return redirect(url_for(endpoint))


@bp.get("/projects/<project_id>/export")
def export(project_id: str):
    try:
        bundle = test_project_service.export_bundle(project_id)
    except FileNotFoundError:
        abort(404)
    payload = json.dumps(bundle, ensure_ascii=False, indent=2)
    return send_file(
        BytesIO(payload.encode("utf-8")),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"test-project-{project_id}.json",
    )


@bp.post("/api/projects/<project_id>/autosave")
def autosave(project_id: str):
    payload = request.get_json(silent=True) or {}
    step = payload.get("step", "")
    fields = payload.get("fields") or {}
    if not isinstance(fields, dict):
        return jsonify({"error": "fields 必须是对象"}), 400
    try:
        project = test_project_service.update_state(
            project_id,
            step,
            fields,
            current_step=test_project_service.STEP_NUMBERS.get(step),
            status="draft" if step == "entry" else "in_progress",
        )
    except FileNotFoundError:
        return jsonify({"error": "测试项目不存在"}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        ok=True,
        revision=project["revision"],
        updated_at=project["updated_at"],
        undo_available=bool(project.get("history")),
    )


@bp.post("/api/projects/<project_id>/undo")
def undo(project_id: str):
    try:
        project = test_project_service.undo(project_id)
    except FileNotFoundError:
        return jsonify({"error": "测试项目不存在"}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        ok=True,
        revision=project["revision"],
        updated_at=project["updated_at"],
        current_step=project["current_step"],
        undo_available=bool(project.get("history")),
    )
