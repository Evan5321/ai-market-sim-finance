"""静态资源蓝图（导出端点已实现在 api.py 的 /api/export/* 路由下）。"""
from flask import Blueprint

bp = Blueprint("assets", __name__)
