"""Flask 应用工厂。"""
import logging

from flask import Flask

from app.config import Settings, get_settings
from app.routes import api, assets, main


def create_app() -> Flask:
    """创建并配置 Flask 应用实例。"""
    settings: Settings = get_settings()

    app = Flask(__name__)
    app.config["SETTINGS"] = settings
    app.config["APP_PORT"] = settings.app_port
    app.config["DEBUG"] = settings.debug
    app.config["SECRET_KEY"] = settings.secret_key

    # 注册蓝图
    app.register_blueprint(main.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(assets.bp)

    _setup_logging(settings)
    return app


def _setup_logging(settings: Settings) -> None:
    """配置全局日志（进度可见性 FR-09 依赖完整日志链路）。"""
    logging.basicConfig(
        level=logging.DEBUG if settings.debug else logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
