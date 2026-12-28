# -*- coding: utf-8 -*-
"""LNP Formulation Lab —— Flask 模块化单体入口。"""
from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, g, jsonify, render_template, request, session, url_for as flask_url_for
from werkzeug.exceptions import HTTPException

WEB_ROOT = Path(__file__).resolve().parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from config import get_config  # noqa: E402
from infrastructure.artifacts import ArtifactProvider  # noqa: E402
from infrastructure.cache import TTLCache  # noqa: E402
from infrastructure.data_provider import DataProvider  # noqa: E402
from infrastructure.errors import APIError  # noqa: E402
from infrastructure.feedback import submit_feedback  # noqa: E402
from infrastructure.http import read_json_body  # noqa: E402
from infrastructure.model_provider import ModelProvider  # noqa: E402
from infrastructure.security import (  # noqa: E402
    RateLimiter, client_key, ensure_csrf_token, verify_csrf,
)
from infrastructure.task_provider import TaskProvider  # noqa: E402
from i18n import clean_note, js_bundle, translate_html, translate_note  # noqa: E402
from modules.evaluate.routes import evaluate_api_bp, evaluate_bp  # noqa: E402
from modules.evaluate.service import EvaluateService  # noqa: E402
from modules.evidence.routes import evidence_api_bp, evidence_bp  # noqa: E402
from modules.evidence.service import EvidenceService  # noqa: E402
from modules.explore.routes import explore_api_bp, explore_bp  # noqa: E402
from modules.explore.service import ExploreService  # noqa: E402
from modules.registries.lipid import LipidRegistry  # noqa: E402
from modules.registries.target import LiteratureRegistry, TargetRegistry  # noqa: E402
from modules.screening.routes import screening_api_bp, screening_bp  # noqa: E402
from modules.screening.service import ScreeningService  # noqa: E402
from schemas.api import error_body, new_request_id, ok  # noqa: E402


DEFAULT_CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self' https://www.modelscope.cn https://modelscope.cn https://*.modelscope.cn"
)


def _is_api_request() -> bool:
    return request.path.startswith("/api/")


def create_app(config_name: str | None = None) -> Flask:
    cfg = get_config(config_name)
    app = Flask(
        __name__,
        template_folder=str(WEB_ROOT / "templates"),
        static_folder=str(WEB_ROOT / "static"),
        static_url_path="/static",
    )
    app.config.from_object(cfg)
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # 基础设施与注册表
    artifacts = ArtifactProvider(cfg.WEB_ROOT)
    limits = cfg.limits()
    features = cfg.features()
    data_provider = DataProvider(cfg.DATA_CSV, cfg.WIDE_CSV, cfg.MACHINE_LEARNING_DIR)
    model_provider = ModelProvider(artifacts, cfg.MACHINE_LEARNING_DIR, limits)
    lipid_registry = LipidRegistry(artifacts)
    target_registry = TargetRegistry(artifacts)
    literature_registry = LiteratureRegistry(artifacts)
    task_provider = TaskProvider(
        max_workers=limits.get("max_concurrent_tasks", 2),
        timeout_seconds=limits.get("task_timeout_seconds", 30),
    )
    limiter = RateLimiter()
    cache = TTLCache(limits.get("cache_ttl_seconds", 3600))

    explore_service = ExploreService(data_provider, artifacts, literature_registry)
    evaluate_service = EvaluateService(cfg, artifacts, target_registry, lipid_registry, model_provider)
    evidence_service = EvidenceService(artifacts, target_registry, model_provider, data_provider)
    screening_service = ScreeningService(cfg, artifacts, lipid_registry, target_registry, model_provider)

    app.extensions["lnp"] = {
        "config": cfg,
        "limits": limits,
        "features": features,
        "artifacts": artifacts,
        "data_provider": data_provider,
        "model_provider": model_provider,
        "lipid_registry": lipid_registry,
        "target_registry": target_registry,
        "literature_registry": literature_registry,
        "tasks": task_provider,
        "limiter": limiter,
        "cache": cache,
        "services": {
            "explore": explore_service,
            "evaluate": evaluate_service,
            "evidence": evidence_service,
            "screening": screening_service,
        },
    }

    # Blueprints
    app.register_blueprint(explore_bp)
    app.register_blueprint(explore_api_bp)
    app.register_blueprint(evaluate_bp)
    app.register_blueprint(evaluate_api_bp)
    app.register_blueprint(evidence_bp)
    app.register_blueprint(evidence_api_bp)
    app.register_blueprint(screening_bp)
    app.register_blueprint(screening_api_bp)

    # ------------------------------------------------------------------
    # 请求生命周期
    # ------------------------------------------------------------------
    @app.before_request
    def _before():
        g.request_id = new_request_id(request.headers.get("X-Request-ID"))
        g.start_time = time.perf_counter()
        lang_arg = request.args.get("lang")
        if lang_arg in ("en", "zh"):
            g.page_lang = lang_arg
        elif request.path == "/":
            g.page_lang = "en"
        else:
            g.page_lang = "zh"
        if app.config.get("PRELOAD_MODELS", False):
            app.extensions["lnp"]["ensure_model_warmup"]()

    # Feature Flags 门控：关闭的功能对应页面与 API 均返回 403
    def _feature_for_path(path: str) -> str | None:
        if path.startswith("/explore"):
            return "explore"
        if path.startswith("/evaluate") or path in (
            "/api/v1/evaluate", "/api/v1/input-preview", "/api/v1/prediction-record/validate",
        ):
            return "evaluate"
        if path.startswith("/evidence") or path.startswith("/api/v1/evidence"):
            return "evidence"
        if path.startswith("/screening") or path == "/api/v1/screening":
            return "screening"
        if path == "/api/v1/feedback":
            return "feedback"
        return None

    @app.before_request
    def _feature_gate():
        ext = app.extensions["lnp"]
        flags = ext["features"]
        path = request.path
        flag = _feature_for_path(path)
        if flag and not flags.get(flag, False):
            raise APIError("FEATURE_DISABLED", f"功能“{flag}”当前未启用", 403)
        if (path.startswith("/explore/compare") or path == "/api/v1/compare") and not flags.get("advanced_comparison", False):
            raise APIError("FEATURE_DISABLED", "高级对比（A/B 与多配方对比）当前未启用", 403)
        return None

    # 限流（仅 API；健康端点豁免）
    @app.before_request
    def _rate_limit():
        if not _is_api_request() or request.method == "OPTIONS":
            return None
        ext = app.extensions["lnp"]
        path = request.path
        if path in ("/api/v1/evaluate", "/api/v1/input-preview", "/api/v1/compare"):
            bucket, limit = "predict", int(ext["limits"].get("predict_per_minute", 60))
        elif path == "/api/v1/screening":
            bucket, limit = "screening", int(ext["limits"].get("screening_per_minute", 12))
        elif path == "/api/v1/feedback":
            bucket, limit = "feedback", int(ext["limits"].get("feedback_per_minute", 10))
        else:
            bucket, limit = "read", int(ext["limits"].get("rate_limit_per_minute", 180))
        allowed, retry = ext["limiter"].check(f"{bucket}:{client_key(request)}", limit, 60)
        if not allowed:
            resp = jsonify(error_body("RATE_LIMITED", "请求过于频繁，请稍后重试", {"retry_after_seconds": retry}, getattr(g, "request_id", "")))
            resp.status_code = 429
            resp.headers["Retry-After"] = str(retry)
            return resp
        return None

    @app.after_request
    def _after(resp):
        rid = getattr(g, "request_id", "")
        if rid:
            resp.headers["X-Request-ID"] = rid
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        # 不设置 X-Frame-Options：魔搭创空间全屏体验页通过 iframe 嵌入应用，
        # 现代浏览器以 CSP frame-ancestors 为准，仅允许本站与魔搭域名嵌入，其余站点仍被拦截。
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        resp.headers.setdefault("Content-Security-Policy", DEFAULT_CSP)
        if request.path.startswith("/api/") or request.path in ("/evaluate", "/screening", "/guide"):
            resp.headers["Cache-Control"] = "no-store"
        elif request.path.startswith("/static/") or request.path == "/i18n.js":
            resp.headers.setdefault("Cache-Control", "public, max-age=3600")
        if app.config.get("ENV_NAME") == "production" and request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if resp.mimetype == "text/html" and getattr(g, "page_lang", "zh") == "en":
            try:
                html = resp.get_data(as_text=True)
                resp.set_data(translate_html(html))
            except Exception:
                app.logger.exception("HTML localization failed")
        start = getattr(g, "start_time", None)
        if start is not None and not request.path.startswith("/static/"):
            ms = (time.perf_counter() - start) * 1000
            app.logger.info("%s %s %s %s %.1fms", rid, request.method, request.path, resp.status_code, ms)
        return resp

    def _localized_url_for(endpoint: str, **values):
        if endpoint not in ("static", "i18n_script"):
            page_lang = getattr(g, "page_lang", "zh")
            if page_lang == "en":
                if endpoint != "home" and "lang" not in values:
                    values["lang"] = "en"
            else:
                if endpoint == "home" and "lang" not in values:
                    values["lang"] = "zh"
        return flask_url_for(endpoint, **values)

    app.jinja_env.globals["url_for"] = _localized_url_for

    def _translate_note_filter(value):
        if getattr(g, "page_lang", "zh") != "en":
            return value
        return translate_note(value)

    app.jinja_env.filters["tr_note"] = _translate_note_filter
    app.jinja_env.filters["clean_note"] = clean_note

    def _switch_lang_url() -> str:
        from urllib.parse import urlencode
        args = request.args.to_dict(flat=False)
        args.pop("lang", None)
        target = "zh" if getattr(g, "page_lang", "zh") == "en" else "en"
        pairs = [(k, v) for k, vals in args.items() for v in vals]
        pairs.append(("lang", target))
        return request.path + "?" + urlencode(pairs)

    @app.context_processor
    def _inject():
        ext = app.extensions["lnp"]
        page_lang = getattr(g, "page_lang", "zh")
        return {
            "app_version": cfg.APP_VERSION,
            "dataset_version": artifacts.dataset_manifest.get("dataset_version"),
            "feature_flags": ext["features"],
            "csrf_token_value": ensure_csrf_token(session),
            "app_name": cfg.APP_NAME,
            "page_lang": page_lang,
            "is_en": page_lang == "en",
            "switch_lang_url": _switch_lang_url(),
        }

    @app.route("/i18n.js")
    def i18n_script():
        runtime = (WEB_ROOT / "static" / "js" / "i18n.js").read_text(encoding="utf-8")
        return Response(js_bundle() + "\n" + runtime, mimetype="application/javascript")

    # ------------------------------------------------------------------
    # 页面路由
    # ------------------------------------------------------------------
    @app.route("/")
    def home():
        dm = artifacts.dataset_manifest
        targets = artifacts.targets()
        return render_template(
            "index.html", active="home", dataset=dm, targets=targets,
            models=artifacts.model_registry.get("models", []),
            boundaries=[
                "锚点：anchor_flag 全库 3895/3895 为 no；仅 P01/P02 通过文字倍数关系登记为 registered。",
                "跨文献不可比：锚点不完整导致跨文献绝对效力不可比。",
                "模型主要学到文献身份：当前 SHAP 实测实验元数据约占 86.3%，配方化学特征约占 13.7%。",
                "四项理化 Web 模型均仅作探索性参考：包封率已有一定候选排序能力，其余三项信号较弱，不构成定量结论。",
            ],
        )

    @app.route("/guide")
    def guide():
        ext = app.extensions["lnp"]
        return render_template(
            "guide.html", active="guide", targets=ext["target_registry"].list(),
            limits=ext["limits"], features=ext["features"],
        )

    # ------------------------------------------------------------------
    # 健康 / 版本 / 能力端点
    # ------------------------------------------------------------------
    @app.route("/health")
    def health():
        return jsonify({"status": "ok", "service": "lnp-formulation-lab", "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})

    @app.route("/ready")
    def ready():
        ext = app.extensions["lnp"]
        data_checks = ext["data_provider"].try_load()
        model_checks = ext["model_provider"].verify_all()
        manifest_ok = True
        manifest_error = None
        try:
            m = ext["artifacts"].manifest
            if not m.get("dataset_version"):
                manifest_ok = False
                manifest_error = "manifest 缺少 dataset_version"
        except Exception as e:
            manifest_ok = False
            manifest_error = f"{type(e).__name__}: {e}"
        data_ok = all(v.get("ok") for v in data_checks.values())
        core_ok = data_ok and manifest_ok
        if not core_ok:
            status, http_code = "not_ready", 503
        elif model_checks["ok"]:
            status, http_code = "ready", 200
        else:
            # 单目标模型故障只降级该目标；数据与只读/证据功能继续服务
            status, http_code = "degraded", 200
        body = {
            "status": status,
            "degraded": not model_checks["ok"],
            "checks": {
                "manifest": {"ok": manifest_ok, "error": manifest_error},
                "data": data_checks,
                "models": model_checks,
            },
        }
        return jsonify(body), http_code

    @app.route("/version")
    def version():
        ext = app.extensions["lnp"]
        art = ext["artifacts"]
        manifest = art.manifest
        return jsonify({
            "app_name": ext["config"].APP_NAME,
            "app_version": ext["config"].APP_VERSION,
            "api_version": ext["config"].API_VERSION,
            "schema_version": ext["config"].SCHEMA_VERSION,
            "dataset_version": manifest.get("dataset_version"),
            "code_version": manifest.get("code_version"),
            "registry_versions": manifest.get("registry_versions"),
            "model_versions": manifest.get("model_versions"),
            "generated_at": manifest.get("generated_at"),
        })

    @app.route("/capabilities")
    def capabilities():
        ext = app.extensions["lnp"]
        checks = ext["model_provider"].verify_all()
        model_status = {}
        degraded = []
        for entry in ext["artifacts"].model_registry.get("models", []):
            tk = entry["target_key"]
            ok = bool(checks["models"].get(tk, {}).get("ok"))
            model_status[tk] = {
                "ok": ok,
                "model_id": entry.get("model_id"),
                "version": entry.get("version"),
                "status": "available" if ok else "degraded",
            }
            if not ok:
                degraded.append(tk)
        targets = []
        for t in ext["target_registry"].list():
            tk = t["target_key"]
            available = bool(t.get("model_id")) and t.get("readiness") in ("Ready", "Limited") and model_status.get(tk, {}).get("ok", False)
            targets.append({
                "target_key": tk, "label": t["label"], "readiness": t["readiness"],
                "model_id": t.get("model_id"), "unit": t["unit"],
                "available": available,
                "service_status": "available" if available else ("degraded" if t.get("model_id") else "not_ready"),
            })
        return jsonify({
            "app_version": ext["config"].APP_VERSION,
            "api_version": ext["config"].API_VERSION,
            "feature_flags": ext["features"],
            "limits": ext["limits"],
            "targets": targets,
            "model_status": model_status,
            "degraded": bool(degraded),
            "degraded_targets": degraded,
            "no_login": True,
            "server_persists_prediction_inputs": False,
        })

    @app.route("/api/v1/feedback", methods=["POST"])
    def api_feedback():
        ext = app.extensions["lnp"]
        if not ext["features"].get("feedback", False):
            raise APIError("FEATURE_DISABLED", "反馈入口当前未启用", 403)
        body = read_json_body()
        token = request.headers.get("X-CSRF-Token") or body.get("csrf_token")
        if not verify_csrf(session, token):
            raise APIError("CSRF_FAILED", "CSRF 校验失败，请刷新页面后重试", 403)
        if len(str(body.get("message", "")).encode("utf-8")) > 4096:
            raise APIError("PAYLOAD_TOO_LARGE", "反馈正文超过长度限制", 413)
        result = submit_feedback(ext["config"].RUNTIME_DIR, body, ext["config"].APP_VERSION, getattr(g, "request_id", ""))
        return jsonify(ok(result, meta={"request_id": getattr(g, "request_id", ""), "api_version": ext["config"].API_VERSION}))

    # ------------------------------------------------------------------
    # 错误处理
    # ------------------------------------------------------------------
    @app.errorhandler(APIError)
    def _handle_api_error(e: APIError):
        rid = getattr(g, "request_id", "")
        if _is_api_request():
            resp = jsonify(error_body(e.code, e.message, e.details, rid))
            resp.status_code = e.status
            return resp
        return render_template("error.html", active="", code=e.status, title=e.code, message=e.message), e.status

    @app.errorhandler(HTTPException)
    def _handle_http(e: HTTPException):
        rid = getattr(g, "request_id", "")
        if _is_api_request():
            code = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED",
                    413: "PAYLOAD_TOO_LARGE", 415: "UNSUPPORTED_MEDIA_TYPE"}.get(e.code, "HTTP_ERROR")
            resp = jsonify(error_body(code, e.description or e.name, None, rid))
            resp.status_code = e.code or 500
            return resp
        return render_template("404.html", active="", message=e.description) if e.code == 404 else render_template("error.html", active="", code=e.code, title=e.name, message=e.description), e.code

    @app.errorhandler(Exception)
    def _handle_unexpected(e: Exception):
        app.logger.exception("Unhandled error %s", getattr(g, "request_id", ""))
        rid = getattr(g, "request_id", "")
        if _is_api_request():
            resp = jsonify(error_body("INTERNAL_ERROR", "服务器内部错误，请稍后重试或提交反馈", None, rid))
            resp.status_code = 500
            return resp
        return render_template("error.html", active="", code=500, title="内部错误", message="服务器处理请求时发生错误，请稍后重试。"), 500

    app.extensions["lnp"]["model_checks_cache"] = None

    # 首个请求即后台预热模型：sklearn/pandas 冷导入与模型加载约 8-9 秒，
    # 放到后台线程可避免第一次点击“评估四项理化指标”时卡在冷加载上。
    warmup_state = {"started": False, "done": False, "ok": None, "seconds": None, "error": None}
    warmup_lock = threading.Lock()
    app.extensions["lnp"]["model_warmup"] = warmup_state

    def _ensure_model_warmup():
        with warmup_lock:
            if warmup_state["started"]:
                return
            warmup_state["started"] = True

        def _run():
            t0 = time.perf_counter()
            try:
                checks = model_provider.verify_all()
                exp_checks = model_provider.warm_exploratory()
                warmup_state["ok"] = bool(checks.get("ok")) and bool(exp_checks.get("ok", True))
            except Exception as e:  # 不阻塞页面；失败留给 /ready 与实际请求报告
                warmup_state["ok"] = False
                warmup_state["error"] = f"{type(e).__name__}: {e}"
                app.logger.exception("模型后台预热失败")
            finally:
                warmup_state["seconds"] = round(time.perf_counter() - t0, 2)
                warmup_state["done"] = True
                app.logger.info("模型后台预热完成 ok=%s 耗时 %.2fs", warmup_state["ok"], warmup_state["seconds"])

        threading.Thread(target=_run, name="lnp-model-warmup", daemon=True).start()

    app.extensions["lnp"]["ensure_model_warmup"] = _ensure_model_warmup
    if app.config.get("PRELOAD_MODELS", False) and app.config.get("ENV_NAME") == "production":
        _ensure_model_warmup()
    return app


# Gunicorn / Flask CLI 入口
app = create_app()


if __name__ == "__main__":
    import os
    # debug reloader 的父进程只负责监视文件；真正提供服务的子进程启动即后台预热模型。
    if app.config.get("PRELOAD_MODELS", False) and (
        not app.config.get("DEBUG", False) or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    ):
        app.extensions["lnp"]["ensure_model_warmup"]()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "7860")), debug=app.config.get("DEBUG", False))