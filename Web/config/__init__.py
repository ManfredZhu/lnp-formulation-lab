# -*- coding: utf-8 -*-
import os

from .base import Config


class DevelopmentConfig(Config):
    ENV_NAME = "development"
    DEBUG = True


class ProductionConfig(Config):
    ENV_NAME = "production"
    DEBUG = False
    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "")

    def __init__(self):
        if not self.SECRET_KEY:
            raise RuntimeError("生产环境必须设置 FLASK_SECRET_KEY")
        if not os.environ.get("LNP_DATA_CSV"):
            # 容器默认路径就是项目目录；允许显式覆盖
            pass


class TestConfig(Config):
    ENV_NAME = "test"
    TESTING = True
    PRELOAD_MODELS = False
    SECRET_KEY = "test-secret-key"
    RUNTIME_DIR = Config.WEB_ROOT / "runtime" / "test"


CONFIGS = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "test": TestConfig,
}


def get_config(name: str | None = None):
    key = (name or os.environ.get("LNP_WEB_ENV") or "development").lower()
    if key not in CONFIGS:
        raise ValueError(f"未知配置环境：{key}")
    return CONFIGS[key]()