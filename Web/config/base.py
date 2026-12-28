# -*- coding: utf-8 -*-
"""LNP Formulation Lab —— 配置基类。

所有路径都从本文件相对定位，不依赖调用者的当前工作目录。
"""
from __future__ import annotations

import json
import os
from pathlib import Path


WEB_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = WEB_ROOT.parent


class Config:
    APP_NAME = "LNP Formulation Lab"
    APP_VERSION = "1.1.0"
    API_VERSION = "v1"
    SCHEMA_VERSION = "1.0"
    PREPROCESS_VERSION = "preprocess-v1.0"
    AD_CONFIG_VERSION = "ad-v1.0"
    SENSITIVITY_VERSION = "sensitivity-v1.0"

    PROJECT_ROOT = PROJECT_ROOT
    WEB_ROOT = WEB_ROOT
    MACHINE_LEARNING_DIR = PROJECT_ROOT / "机器学习"
    DATA_CSV = PROJECT_ROOT / "最终数据" / "lnp_formulation_v2.csv"
    WIDE_CSV = PROJECT_ROOT / "最终数据" / "formulation_wide.csv"
    ANCHORS_PATH = PROJECT_ROOT / "提取数据" / "anchors.json"
    CARDS_DIR = PROJECT_ROOT / "提取数据" / "论文卡片"
    GOVERNANCE_DIR = WEB_ROOT / "governance"
    ARTIFACTS_DIR = WEB_ROOT / "artifacts"
    RUNTIME_DIR = WEB_ROOT / "runtime"
    LIMITS_PATH = WEB_ROOT / "config" / "limits.json"
    FEATURES_PATH = WEB_ROOT / "config" / "features.json"

    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "lnp-dev-only-change-in-production")
    MAX_CONTENT_LENGTH = 128 * 1024
    JSON_SORT_KEYS = False
    SEND_FILE_MAX_AGE_DEFAULT = 3600
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False

    # 运行环境
    ENV_NAME = os.environ.get("LNP_WEB_ENV", "development")
    DEBUG = False
    TESTING = False
    PRELOAD_MODELS = True

    @classmethod
    def load_json(cls, path: Path) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    @classmethod
    def limits(cls) -> dict:
        return cls.load_json(cls.LIMITS_PATH)

    @classmethod
    def features(cls) -> dict:
        return cls.load_json(cls.FEATURES_PATH)