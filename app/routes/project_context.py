"""测试项目与既有流程 session 之间的桥接工具。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from flask import session

from app.services import test_project_service

STEP_ENDPOINTS = {
    1: "main.step1_entry",
    2: "main.step2_input",
    3: "main.step3_persona",
    4: "main.step4_simulation",
    5: "main.step5_analysis",
}

_FLOW_SESSION_KEYS = (
    "project_entry",
    "project_inputs",
    "measurement_model",
    "reused_profile_id",
    "profile_origin",
    "project_id",
    "simulation_id",
)


def reset_flow_session() -> None:
    """切换项目时清空上一个项目残留的流程状态。"""
    for key in _FLOW_SESSION_KEYS:
        session.pop(key, None)


def hydrate_session_from_project(project: dict[str, Any]) -> None:
    """把测试项目里保存的表单快照回填到 session。

    只补齐缺失值，不主动清空当前请求刚写入的 session 数据。
    """
    state = project.get("state", {})
    input_state = state.get("input", {})

    entry = input_state.get("entry") or state.get("entry", {}).get("entry")
    if entry:
        session["project_entry"] = entry

    if input_state:
        current_entry = input_state.get("entry") or session.get("project_entry", "build_product")
        session["measurement_model"] = input_state.get(
            "measurement_model", session.get("measurement_model", "ab_test")
        )
        fields = {
            key: value
            for key, value in input_state.items()
            if key not in ("entry", "measurement_model")
        }
        if fields:
            all_inputs = dict(session.get("project_inputs", {}))
            merged = dict(all_inputs.get(current_entry, {}))
            merged.update(fields)
            all_inputs[current_entry] = merged
            session["project_inputs"] = all_inputs

    links = project.get("links", {})
    if links.get("profile_id"):
        session["reused_profile_id"] = links["profile_id"]
        session["profile_origin"] = links.get("profile_origin", "reused")
    if links.get("simulation_id"):
        session["simulation_id"] = links["simulation_id"]


def ensure_active_test_project() -> dict[str, Any]:
    """返回当前测试项目；没有则自动创建一个快速项目。

    自动创建保证用户直接访问 /step2、/step3 等深链时流程仍可用，
    同时不影响从项目管理页新建/打开项目的标准路径。
    """
    project = test_project_service.get(session.get("test_project_id"))
    if not project:
        project = test_project_service.create(
            f"快速测试项目 {datetime.now():%m-%d %H:%M}",
            "由流程页面自动创建，可在项目列表中继续使用。",
        )
        session["test_project_id"] = project["project_id"]
    hydrate_session_from_project(project)
    return project


def activate_test_project(project: dict[str, Any]) -> None:
    """切换当前项目并重置旧流程状态。"""
    reset_flow_session()
    session["test_project_id"] = project["project_id"]
    hydrate_session_from_project(project)
