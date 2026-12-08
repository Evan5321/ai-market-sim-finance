"""Flask 应用工厂。"""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, session

from app.config import Settings, get_settings
from app.routes import api, assets, main, projects
from app.services import test_project_service
from app.services.metrics.registry import get_registry


def create_app() -> Flask:
    """创建并配置 Flask 应用实例。"""
    settings: Settings = get_settings()

    app = Flask(__name__)
    app.config["SETTINGS"] = settings
    app.config["APP_PORT"] = settings.app_port
    app.config["DEBUG"] = settings.debug
    app.config["SECRET_KEY"] = settings.secret_key

    # 注册蓝图
    app.register_blueprint(projects.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(assets.bp)

    # 指标注册表启动校验（fail-fast：非法注册条目直接阻止应用启动）
    get_registry()

    @app.context_processor
    def _inject_test_project():
        """把所有页面共享的当前测试项目注入模板。"""
        return {
            "test_project": test_project_service.get(session.get("test_project_id"))
        }

    _setup_logging(settings)
    app.logger.info("Flask 应用已启动，vendor=%s", settings.llm_default_vendor)
    return app


def _setup_logging(settings: Settings) -> None:
    """配置全局日志：控制台 + logs/app.log 文件（10MB 轮转，保留 3 份）。

    进度可见性（FR-09）依赖完整日志链路。
    """
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / "app.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG if settings.debug else logging.INFO)

    # 避免重复添加 handler（Flask debug 模式可能重新加载）
    if root_logger.handlers:
        return

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 控制台
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root_logger.addHandler(console)

    # 文件（10MB 轮转，保留 3 份）
    file_handler = RotatingFileHandler(
        log_file, maxBytes=10 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root_logger.addHandler(file_handler)
