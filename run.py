"""应用入口。

用法：
    python run.py
"""
from app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=app.config.get("APP_PORT", 5000),
        debug=app.config.get("DEBUG", False),
    )
